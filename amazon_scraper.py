import logging
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager


SEARCH_URL = "https://www.amazon.in/s?k=laptop&page={page_number}"
TOTAL_PAGES = 3
PAGE_LOAD_TIMEOUT = 20
OUTPUT_DIR = Path("output")
TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"
CSV_COLUMNS = [
    "Image URL",
    "Title",
    "Rating",
    "Price",
    "Ad / Organic Result",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def setup_driver():
    """Configure and return a Chrome WebDriver instance."""
    logger.info("Launching browser")

    chrome_options = Options()
    chrome_options.add_argument("--start-maximized")
    chrome_options.add_argument("--disable-notifications")
    chrome_options.add_argument("--disable-popup-blocking")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )

    service = Service(ChromeDriverManager().install())
    return webdriver.Chrome(service=service, options=chrome_options)


def _clean_text(value):
    if not value:
        return ""
    return " ".join(value.split())


def _is_sponsored(product_element):
    if product_element.get("data-component-type") == "sp-sponsored-result":
        return True

    sponsored_selectors = (
        ".puis-sponsored-label-text",
        ".s-sponsored-label-text",
        '[data-component-type="sp-sponsored-result"]',
        '[aria-label*="Sponsored"], [aria-label*="sponsored"], '
        '[title*="Sponsored"], [title*="sponsored"]',
    )

    for selector in sponsored_selectors:
        if product_element.select_one(selector):
            return True

    for text in product_element.stripped_strings:
        if text.strip().lower() == "sponsored":
            return True

    return False


def extract_product(product_element):
    """Extract laptop listing data from one Amazon search result container."""
    product = {
        "_ASIN": product_element.get("data-asin", "").strip(),
        "Image URL": "",
        "Title": "",
        "Rating": "",
        "Price": "",
        "Ad / Organic Result": "Organic",
    }

    try:
        image = product_element.select_one("img.s-image")
        if image:
            product["Image URL"] = image.get("src", "").strip()

        title = product_element.select_one("h2 a span")
        if not title:
            title = product_element.select_one("h2 span")
        if title:
            product["Title"] = _clean_text(title.get_text(" ", strip=True))

        rating = product_element.select_one("span.a-icon-alt")
        if rating:
            rating_text = _clean_text(rating.get_text(" ", strip=True))
            if "out of" in rating_text.lower():
                product["Rating"] = rating_text.split()[0]

        price = product_element.select_one("span.a-price span.a-offscreen")
        if price:
            product["Price"] = _clean_text(price.get_text(" ", strip=True))

        if _is_sponsored(product_element):
            product["Ad / Organic Result"] = "Sponsored / Ad"
    except Exception as error:
        logger.warning("Recoverable product extraction error: %s", error)

    return product


def scrape_page(driver):
    """Parse the current page and return all extracted product listings."""
    soup = BeautifulSoup(driver.page_source, "html.parser")
    product_cards = soup.select('div[data-component-type="s-search-result"]')
    logger.info("Number of search result containers found: %s", len(product_cards))

    products = []

    for product_card in product_cards:
        asin = product_card.get("data-asin", "").strip()
        if not asin:
            continue

        try:
            product = extract_product(product_card)
        except Exception as error:
            logger.warning("Recoverable product extraction error: %s", error)
            continue

        if not product["Title"] or not (product["Image URL"] or product["Price"]):
            continue

        products.append(product)

    logger.info("Number of valid products extracted: %s", len(products))
    return products


def save_to_csv(products):
    """Save scraped product data to a timestamped CSV file."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime(TIMESTAMP_FORMAT)
    filename = OUTPUT_DIR / f"amazon_laptops_{timestamp}.csv"

    csv_rows = [
        {column: product.get(column, "") for column in CSV_COLUMNS}
        for product in products
    ]
    dataframe = pd.DataFrame(csv_rows, columns=CSV_COLUMNS)
    dataframe.to_csv(filename, index=False, encoding="utf-8-sig")

    logger.info("CSV save location: %s", filename)
    return str(filename)


def main():
    logger.info("Script start")
    driver = None

    try:
        driver = setup_driver()
        all_products = []

        for page_number in range(1, TOTAL_PAGES + 1):
            logger.info("Processing page %s", page_number)
            page_url = SEARCH_URL.format(page_number=page_number)
            driver.get(page_url)

            WebDriverWait(driver, PAGE_LOAD_TIMEOUT).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, 'div[data-component-type="s-search-result"]')
                )
            )
            logger.info("Page %s load success", page_number)

            page_products = scrape_page(driver)
            logger.info(
                "Products found on page %s: %s",
                page_number,
                len(page_products),
            )

            print(f"\n--- Page {page_number} ---")
            for index, product in enumerate(page_products[:10], start=1):
                print(index, product["Title"])

            all_products.extend(page_products)

        logger.info("Total products collected: %s", len(all_products))
        filename = save_to_csv(all_products)
        logger.info("CSV saved successfully")

        print(f"Scraped {len(all_products)} products")
        print(f"Saved CSV file: {filename}")
        logger.info("Script completion")
    except Exception as error:
        logger.exception("Script failed: %s", error)
        raise
    finally:
        if driver:
            driver.quit()
            logger.info("Browser closed")


if __name__ == "__main__":
    main()
