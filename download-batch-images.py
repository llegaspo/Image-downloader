#!/usr/bin/env python3

import argparse
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup


IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
    ".svg", ".bmp", ".tiff", ".ico", ".avif"
}


def get_filename_from_url(image_url, content_type=None, index=None):
    parsed = urlparse(image_url)
    filename = os.path.basename(parsed.path)
    filename = unquote(filename)

    if filename and Path(filename).suffix.lower() in IMAGE_EXTENSIONS:
        return filename

    extension = None

    if content_type:
        clean_content_type = content_type.split(";")[0].strip().lower()

        if clean_content_type == "image/avif":
            extension = ".avif"
        else:
            extension = mimetypes.guess_extension(clean_content_type)

    if not extension:
        extension = ".jpg"

    return f"image_{index}{extension}"


def make_unique_path(output_folder, filename):
    output_path = Path(output_folder) / filename

    if not output_path.exists():
        return output_path

    stem = output_path.stem
    suffix = output_path.suffix

    counter = 1
    while True:
        new_path = Path(output_folder) / f"{stem}_{counter}{suffix}"
        if not new_path.exists():
            return new_path
        counter += 1


def extract_images_from_srcset(srcset_value, base_url):
    urls = []

    for part in srcset_value.split(","):
        candidate = part.strip().split(" ")[0]
        if candidate and not candidate.startswith("data:"):
            urls.append(urljoin(base_url, candidate))

    return urls


def extract_inline_background_images(style_value, base_url):
    urls = []

    matches = re.findall(r"url\(['\"]?(.*?)['\"]?\)", style_value)
    for match in matches:
        if match and not match.startswith("data:"):
            urls.append(urljoin(base_url, match))

    return urls


def collect_image_urls(page_url, html, div_class):
    soup = BeautifulSoup(html, "html.parser")
    image_urls = set()

    target_divs = soup.find_all("div", class_=div_class)

    if not target_divs:
        print(f"No divs found with class: {div_class}")
        return []

    for div in target_divs:
        # Standard <img> tags and common lazy-loading attributes
        for img in div.find_all("img"):
            for attr in [
                "src",
                "data-src",
                "data-original",
                "data-lazy-src",
                "data-image",
                "data-url",
            ]:
                value = img.get(attr)
                if value and not value.startswith("data:"):
                    image_urls.add(urljoin(page_url, value))

            srcset = img.get("srcset")
            if srcset:
                image_urls.update(extract_images_from_srcset(srcset, page_url))

        # <source> tags inside <picture>
        for source in div.find_all("source"):
            srcset = source.get("srcset")
            if srcset:
                image_urls.update(extract_images_from_srcset(srcset, page_url))

        # Inline background images inside the matching div
        for tag in div.find_all(style=True):
            image_urls.update(extract_inline_background_images(tag["style"], page_url))

        # Background image directly on the matching div itself
        if div.get("style"):
            image_urls.update(extract_inline_background_images(div["style"], page_url))

    return sorted(image_urls)


def download_image(session, image_url, output_folder, index):
    try:
        response = session.get(image_url, stream=True, timeout=30)
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "")

        if "image" not in content_type.lower():
            print(f"Skipping non-image URL: {image_url}")
            return

        filename = get_filename_from_url(image_url, content_type, index)
        output_path = make_unique_path(output_folder, filename)

        with open(output_path, "wb") as file:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    file.write(chunk)

        print(f"Downloaded: {image_url} -> {output_path}")

    except requests.RequestException as error:
        print(f"Failed to download {image_url}: {error}")


def download_images_from_page(page_url, output_folder, div_class):
    Path(output_folder).mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 image-downloader/1.0"
    })

    response = session.get(page_url, timeout=30)
    response.raise_for_status()

    image_urls = collect_image_urls(page_url, response.text, div_class)

    print(f"Found {len(image_urls)} image(s) inside div.{div_class}")

    for index, image_url in enumerate(image_urls, start=1):
        download_image(session, image_url, output_folder, index)


def main():
    parser = argparse.ArgumentParser(
        description="Download images from divs with a specific class on a single webpage."
    )

    parser.add_argument(
        "url",
        help="The webpage URL to download images from."
    )

    parser.add_argument(
        "output_folder",
        help="Folder where images will be saved."
    )

    parser.add_argument(
        "div_class",
        help="The class name of the div to search inside."
    )

    args = parser.parse_args()

    download_images_from_page(args.url, args.output_folder, args.div_class)


if __name__ == "__main__":
    main()