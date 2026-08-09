from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

TEI_NS = "http://www.tei-c.org/ns/1.0"
XML_NS = "http://www.w3.org/XML/1998/namespace"
ET.register_namespace("", TEI_NS)
ET.register_namespace("xml", XML_NS)


def q(name):
    return f"{{{TEI_NS}}}{name}"


def add_tei_header(root, file_id):
    header = ET.SubElement(root, q("teiHeader"))
    file_desc = ET.SubElement(header, q("fileDesc"))
    title_stmt = ET.SubElement(file_desc, q("titleStmt"))
    ET.SubElement(title_stmt, q("title")).text = file_id
    publication_stmt = ET.SubElement(file_desc, q("publicationStmt"))
    publisher = ET.SubElement(publication_stmt, q("publisher"))
    ET.SubElement(publisher, q("orgName"), {"ref": "sample"})
    ET.SubElement(publication_stmt, q("pubPlace")).text = "The Internet"
    source_desc = ET.SubElement(file_desc, q("sourceDesc"))
    bibl = ET.SubElement(source_desc, q("bibl"))
    ET.SubElement(bibl, q("author")).text = "著者名"
    ET.SubElement(bibl, q("title")).text = "書名"
    ET.SubElement(bibl, q("pubPlace")).text = "出版地"
    ET.SubElement(bibl, q("publisher")).text = "出版社"
    ET.SubElement(bibl, q("date")).text = "出版年"


def indent_tei_body(body):
    children = list(body)
    if not children:
        body.text = "\n    "
        return
    body.text = "\n      "
    for index, element in enumerate(children):
        name = element.tag.rsplit("}", 1)[-1]
        existing_tail = element.tail or ""
        if index == len(children) - 1:
            element.tail = existing_tail.rstrip() + "\n    " if name == "lb" else "\n    "
            continue
        next_name = children[index + 1].tag.rsplit("}", 1)[-1]
        next_indent = "\n        " if next_name == "lb" else "\n      "
        element.tail = existing_tail.rstrip() + next_indent if name == "lb" else next_indent


def write_tei_xml(api, project, xml_path: Path):
    file_id = api._safe_id(api.source_name or "document")
    root = ET.Element(q("TEI"))
    add_tei_header(root, file_id)
    facsimile = ET.SubElement(root, q("facsimile"))
    text = ET.SubElement(root, q("text"))
    body = ET.SubElement(text, q("body"))
    body_div = ET.SubElement(body, q("div"), {"type": "body"})

    ordered = sorted(project["regions"], key=lambda item: int(item.get("order", 0)))
    total = api._count_batch_tasks(ordered)
    completed = 0
    errors = []

    for page_index, page_path in enumerate(api.pages):
        page_number = page_index + 1
        page_id = f"{file_id}.{page_number:03}"
        ET.SubElement(body_div, q("pb"), {"facs": f"#{page_id}"})

        with Image.open(page_path) as image:
            page_width, page_height = image.size
            override_map = project.get("overrides", {}).get(str(page_index), {})

            for region_index, region in enumerate(ordered):
                if not api._region_applies_to_page(region, page_index):
                    continue

                range_code = api._alpha_code(region_index)
                surface_id = f"{page_id}.{range_code}"
                rect = override_map.get(region["id"], region)
                x = max(0, round(float(rect["x"]) * page_width))
                y = max(0, round(float(rect["y"]) * page_height))
                width = max(1, round(float(rect["width"]) * page_width))
                height = max(1, round(float(rect["height"]) * page_height))
                right = min(page_width, x + width)
                bottom = min(page_height, y + height)

                crop_path = api.CROPS_DIR / f"{surface_id}.jpg"
                image.crop((x, y, right, bottom)).convert("RGB").save(crop_path, quality=95)

                surface = ET.SubElement(
                    facsimile, q("surface"),
                    {
                        f"{{{XML_NS}}}id": surface_id,
                        "facs": f"jpg/{page_path.name}",
                        "ulx": "0", "uly": "0",
                        "lrx": str(page_width), "lry": str(page_height),
                    },
                )

                try:
                    lines = api._run_ndlocr(crop_path)
                    for line_index, line in enumerate(lines, start=1):
                        line_id = f"{surface_id}.{line_index:03}"
                        lx, ly, line_width, line_height = api._line_rect(line["boundingBox"])
                        ulx, uly = x + lx, y + ly
                        ET.SubElement(
                            surface, q("zone"),
                            {
                                f"{{{XML_NS}}}id": line_id,
                                "ulx": str(ulx), "uly": str(uly),
                                "lrx": str(ulx + line_width), "lry": str(uly + line_height),
                            },
                        )
                        lb = ET.SubElement(body_div, q("lb"), {"n": line_id, "facs": f"#{line_id}"})
                        lb.tail = line["text"]
                except Exception as error:
                    errors.append(f"画像{page_number} {region.get('name', range_code)}: {error}")

                completed += 1
                api._set_progress(completed, total, errors=list(errors))

    ET.indent(root, space="  ")
    indent_tei_body(body_div)
    ET.ElementTree(root).write(xml_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    return errors
