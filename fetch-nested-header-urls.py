#!/usr/bin/env python3

import argparse
import json
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag


SKIP_HREF_PREFIXES = (
    "javascript:",
    "mailto:",
    "tel:",
)


def clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def is_real_link(href):
    if not href:
        return False

    href = href.strip()

    if href == "#":
        return False

    return not href.lower().startswith(SKIP_HREF_PREFIXES)


def normalize_url(base_url, href):
    return urljoin(base_url, href.strip())


def get_own_anchor(li):
    """
    Gets the first anchor that belongs directly to this <li>,
    not anchors inside nested child <li> elements.
    """
    for anchor in li.find_all("a"):
        nearest_li = anchor.find_parent("li")
        if nearest_li == li:
            return anchor

    return None


def get_direct_child_lists(li):
    """
    Finds nested <ul>/<ol> lists that belong directly to this <li>,
    even if wrapped in divs.

    Example:
      <li>
        <a>Category</a>
        <div>
          <ul>
            <li><a>Child</a></li>
          </ul>
        </div>
      </li>
    """
    child_lists = []

    for nested_list in li.find_all(["ul", "ol"]):
        nearest_li = nested_list.find_parent("li")

        if nearest_li == li:
            child_lists.append(nested_list)

    return child_lists


def parse_li(li, base_url):
    anchor = get_own_anchor(li)

    if anchor:
        label = clean_text(anchor.get_text(" ", strip=True))
        href = anchor.get("href")

        node = {
            "label": label,
            "url": normalize_url(base_url, href) if is_real_link(href) else None,
            "children": []
        }
    else:
        own_text_parts = []

        for child in li.children:
            if isinstance(child, str):
                own_text_parts.append(child)
            elif isinstance(child, Tag) and child.name not in ["ul", "ol", "div"]:
                own_text_parts.append(child.get_text(" ", strip=True))

        label = clean_text(" ".join(own_text_parts))

        node = {
            "label": label,
            "url": None,
            "children": []
        }

    for child_list in get_direct_child_lists(li):
        for child_li in child_list.find_all("li", recursive=False):
            child_node = parse_li(child_li, base_url)
            if child_node:
                node["children"].append(child_node)

    return node


def parse_list(list_tag, base_url):
    nodes = []

    for li in list_tag.find_all("li", recursive=False):
        node = parse_li(li, base_url)
        if node:
            nodes.append(node)

    return nodes


def remove_empty_values(nodes):
    cleaned = []

    for node in nodes:
        item = {}

        if node.get("label"):
            item["label"] = node["label"]

        if node.get("url"):
            item["url"] = node["url"]

        if node.get("children"):
            item["children"] = remove_empty_values(node["children"])

        if item:
            cleaned.append(item)

    return cleaned


def print_text(nodes, indent=0):
    for node in nodes:
        prefix = "  " * indent
        label = node.get("label", "")

        if node.get("url"):
            print(f"{prefix}- {label} -> {node['url']}")
        else:
            print(f"{prefix}- {label}")

        if node.get("children"):
            print_text(node["children"], indent + 1)


def to_markdown(nodes, indent=0):
    lines = []

    for node in nodes:
        prefix = "  " * indent
        label = node.get("label", "")

        if node.get("url"):
            lines.append(f"{prefix}- [{label}]({node['url']})")
        else:
            lines.append(f"{prefix}- {label}")

        if node.get("children"):
            lines.extend(to_markdown(node["children"], indent + 1))

    return lines


def find_target_list(soup, selector=None, list_class=None, index=1):
    """
    Finds the target list.

    Priority:
    1. CSS selector, e.g. ul.nav.site-nav
    2. First ul/ol with a given class, e.g. site-nav
    3. First ul/ol on the page
    """
    lists = []

    if selector:
        selected = soup.select(selector)
        lists = [tag for tag in selected if tag.name in ["ul", "ol"]]

    elif list_class:
        lists = soup.find_all(
            lambda tag:
                tag.name in ["ul", "ol"]
                and list_class in tag.get("class", [])
        )

    else:
        lists = soup.find_all(["ul", "ol"])

    if not lists:
        raise ValueError("No matching list found.")

    if index < 1 or index > len(lists):
        raise ValueError(f"List index {index} is out of range. Found {len(lists)} matching list(s).")

    return lists[index - 1]


def scrape_first_list_hierarchy(page_url, selector=None, list_class=None, index=1):
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 nested-list-link-scraper/1.0"
    })

    response = session.get(page_url, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    target_list = find_target_list(
        soup,
        selector=selector,
        list_class=list_class,
        index=index
    )

    tree = parse_list(target_list, page_url)

    return remove_empty_values(tree)


def main():
    parser = argparse.ArgumentParser(
        description="Recursively extract link hierarchy from the first matching <ul>/<ol> list."
    )

    parser.add_argument(
        "url",
        help="Page URL containing the header/menu."
    )

    parser.add_argument(
        "--selector",
        help='CSS selector for the target list, e.g. "ul.nav.site-nav".'
    )

    parser.add_argument(
        "--list-class",
        help='Class name of the target list, e.g. "site-nav".'
    )

    parser.add_argument(
        "--index",
        type=int,
        default=1,
        help="Which matching list to use. Default: 1."
    )

    parser.add_argument(
        "--format",
        choices=["text", "json", "markdown"],
        default="text",
        help="Output format. Default: text."
    )

    parser.add_argument(
        "--output",
        help="Optional output file path."
    )

    args = parser.parse_args()

    data = scrape_first_list_hierarchy(
        args.url,
        selector=args.selector,
        list_class=args.list_class,
        index=args.index
    )

    if args.format == "json":
        output = json.dumps(data, indent=2, ensure_ascii=False)

    elif args.format == "markdown":
        output = "\n".join(to_markdown(data))

    else:
        if args.output:
            lines = []

            def collect_text(nodes, indent=0):
                for node in nodes:
                    prefix = "  " * indent

                    if node.get("url"):
                        lines.append(f"{prefix}- {node['label']} -> {node['url']}")
                    else:
                        lines.append(f"{prefix}- {node['label']}")

                    if node.get("children"):
                        collect_text(node["children"], indent + 1)

            collect_text(data)
            output = "\n".join(lines)
        else:
            print_text(data)
            return

    if args.output:
        with open(args.output, "w", encoding="utf-8") as file:
            file.write(output)

        print(f"Saved output to: {args.output}")
    else:
        print(output)


if __name__ == "__main__":
    main()