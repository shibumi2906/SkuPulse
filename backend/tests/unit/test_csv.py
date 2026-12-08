import io
import stat
import zipfile

import pytest

from app.connectors.csv import parse_upload
from app.domain.data import Dataset

PRODUCT_HEADER = "sku,title,category,priority,active\n"
PRODUCT = "P-1,Operations Kit,,true,true\n"


def bundle(name, content, *, symlink=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if symlink:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, content)
        else:
            archive.writestr(name, content)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name",
    [
        "../products.csv",
        "/products.csv",
        "C:/products.csv",
        "folder/products.csv",
        "nested.zip",
        "..\\products.csv",
    ],
)
def test_invalid_archive_path(name):
    result = parse_upload(bundle(name, PRODUCT_HEADER + PRODUCT), None, "bundle.zip", 100)
    assert result.error_count == 1
    assert result.errors[0].code == "INVALID_ARCHIVE"
    assert not result.rows


def test_symlink_nested_duplicate_and_large_archives():
    data = PRODUCT_HEADER + PRODUCT
    cases = [
        bundle("products.csv", data, symlink=True),
        bundle("products.csv", bundle("products.csv", data)),
        bundle("products.csv", " " * (20 * 1024 * 1024 + 1)),
    ]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("products.csv", data)
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("products.csv", data)
    cases.append(stream.getvalue())
    for payload in cases:
        assert parse_upload(payload, None, "bundle.zip", 100).errors[0].code == "INVALID_ARCHIVE"


def test_reordered_header_and_duplicate_natural_keys():
    source = b"title,active,category,sku,priority\nKit,true,,P-1,false\nOther,true,,P-1,true\n"
    result = parse_upload(source, Dataset.PRODUCTS, "products.csv", 100)
    assert result.counts == {Dataset.PRODUCTS: 2}
    assert result.rows[Dataset.PRODUCTS][0][1].category is None
    assert result.errors[0].code == "DUPLICATE_KEY"
    assert result.errors[0].row == 3


def test_error_and_combined_row_limits():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("products.csv", PRODUCT_HEADER + PRODUCT)
        archive.writestr(
            "listings.csv",
            "sku,external_listing_id,warehouse_code,lead_time_days,"
            "safety_buffer_days,target_cover_days,min_order_qty,pack_size,map_price,"
            "map_currency\nP-1,L-1,W-1,1,0,1,1,1,,\n",
        )
    report = parse_upload(buffer.getvalue(), None, "bundle.zip", 1)
    assert report.errors[0].code == "ROW_LIMIT"
    invalid = (PRODUCT_HEADER + "P-1,Kit,,1,true\n" * 101).encode()
    report = parse_upload(invalid, Dataset.PRODUCTS, "products.csv", 200)
    assert report.error_count == 101
    assert len(report.errors) == 100


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"sku,title,email,priority,active\n", "INVALID_HEADER"),
        (b"\xff", "INVALID_CSV"),
        (b"sku,title,category,priority,active\nP-1,a,b,true\n", "INVALID_COLUMNS"),
    ],
)
def test_invalid_file_content(payload, code):
    result = parse_upload(payload, Dataset.PRODUCTS, "products.csv", 100)
    assert result.errors[0].code == code


def test_inventory_distinguishes_null_and_zero_and_rejects_invalid_data():
    header = (
        "external_listing_id,warehouse_code,observed_at,available_qty,reserved_qty,"
        "inbound_qty_reported,own_price,currency,has_buy_box,comparable_offer_price\n"
    )
    valid = "L-1,W-1,2026-12-06T09:59:00+02:00,0,,0,,USD,false,0\n"
    parsed = parse_upload((header + valid).encode(), Dataset.INVENTORY, "inventory.csv", 100)
    record = parsed.rows[Dataset.INVENTORY][0][1]
    assert record.available_qty == record.inbound_qty_reported == 0
    assert record.reserved_qty is record.own_price is None
    assert record.comparable_offer_price == 0
    assert record.observed_at.isoformat() == "2026-12-06T07:59:00+00:00"
    for item, replacement in [
        ("+02:00", ""),
        ("USD", "usd"),
        ("USD", "QQQ"),
        (",false,", ",0,"),
        (",0\n", ",1e-6\n"),
        (",0\n", ",1.0000001\n"),
    ]:
        invalid = parse_upload(
            (header + valid.replace(item, replacement)).encode(),
            Dataset.INVENTORY,
            "inventory.csv",
            100,
        )
        assert invalid.error_count > 0
