import csv

import pytest

import product_sync as ps


GOOD_SPECS = {
    "display_type": "PLS LCD, 90Hz", "display_size": "6.7 inches", "resolution": "720 x 1600 pixels",
    "refresh_rate_hz": "90", "os": "Android 15, One UI 7", "chipset": "Mediatek Helio G99 (6 nm)",
    "cpu": "Octa-core (2x2.2 GHz Cortex-A76 & 6x2.0 GHz Cortex-A55)", "gpu": "Mali-G57 MC2",
    "main_camera": "50 MP + 2 MP depth", "main_camera_mp": "50", "selfie_camera": "8 MP",
    "selfie_camera_mp": "8", "battery": "5000 mAh", "battery_mah": "5000", "charging": "25W wired",
    "charging_w": "25", "colors": "Black, Green",
}


def master_row(**values):
    row = {column: "" for column in ps.MASTER_COLUMNS}
    row.update(values)
    return row


@pytest.mark.parametrize("name, model, memory", [
    ("Samsung Galaxy A07 4GB/64GB", "Samsung Galaxy A07", "4/64"),
    ("itel City 200 4GB + 128GB", "itel City 200", "4/128"),
    ("itel A200 Plus ( 4GB/128GB", "itel A200 Plus", "4/128"),
    ("Apple iPhone 18 Pro 1TB", "Apple iPhone 18 Pro", "1024GB"),
    ("Xiaomi POCO C85 256GB", "Xiaomi POCO C85", "256GB"),
    ("TECNO CAMON 50 128GB", "TECNO CAMON 50", "128GB"),
    ("Samsung Galaxy S26+ 256GB", "Samsung Galaxy S26+", "256GB"),
    ("itel A300+ 6GB/128GB", "itel A300+", "6/128"),
    ("itel A200 4GB +128GB", "itel A200", "4/128"),
])
def test_split_daraz_name(name, model, memory):
    assert ps.split_daraz_name(name) == (model, memory)


def test_display_model_follows_catalog_naming():
    assert ps.display_model("Oppo", "OPPO Reno 16F") == "Oppo Reno 16F"
    assert ps.display_model("Xiaomi", "Xiaomi Redmi Note 17") == "Redmi Note 17"
    assert ps.display_model("Xiaomi", "Xiaomi POCO C85") == "POCO C85"
    assert ps.display_model("Xiaomi", "Xiaomi 17T 5G") == "Xiaomi 17T 5G"
    assert ps.display_model("Xiaomi", "Xiaomi MI 15T 5G") == "Xiaomi 15T 5G"
    assert ps.display_model("Samsung", "Samsung A57 5G") == "Samsung Galaxy A57 5G"
    assert ps.display_model("Tecno", "TECNO Spark 50 Pro") == "Tecno Spark 50 Pro"


def test_model_key_tolerates_plus_spacing_and_5g():
    assert ps.model_key("Tecno Spark 40 Pro+") == ps.model_key("Tecno SPARK 40 Pro Plus")
    assert ps.model_key("realme Note 60X") == ps.model_key("realme Note 60x")
    assert ps.model_key("Samsung Galaxy A57 5G", loose=True) == ps.model_key("Samsung Galaxy A57", loose=True)


def test_source_products_keeps_mobile_in_selected_ventures_once_per_product():
    rows = [
        {"venture": "PK", "brand_name": "Samsung", "product_id": "924758885", "Category": "Mobile",
         "short_item_eng_name": "Samsung Galaxy A07 4GB/64GB"},
        {"venture": "PK", "brand_name": "Samsung", "product_id": "924758885", "Category": "Mobile",
         "short_item_eng_name": "Samsung Galaxy A07 4GB/64GB"},
        {"venture": "PK", "brand_name": "Apple", "product_id": "1958146629", "Category": "IoT",
         "short_item_eng_name": "Apple AirPods 4"},
        {"venture": "NP", "brand_name": "Vivo", "product_id": "1", "Category": "Mobile",
         "short_item_eng_name": "vivo Y05 4GB/64GB"},
        {"venture": "BD", "brand_name": "OPPO", "product_id": "568401929", "Category": "Mobile",
         "short_item_eng_name": "OPPO A6 6GB/128GB"},
    ]
    products = ps.source_products(rows)
    assert [(p.venture, p.brand, p.model, p.memory) for p in products] == [
        ("PK", "Samsung", "Samsung Galaxy A07", "4/64"),
        ("BD", "Oppo", "Oppo A6", "6/128"),
    ]
    assert products[1].url == "https://www.daraz.com.bd/i568401929.html"


def test_merge_attaches_ids_copies_sibling_specs_and_queues_unknown_models():
    rows = [
        master_row(venture="PK", brand="Samsung", model="Samsung Galaxy A07", memory="4/64",
                   sku_id="pk-samsung-samsung-galaxy-a07-4-64", **GOOD_SPECS),
        master_row(venture="PK", brand="Apple", model="Apple iPhone 17", memory="8/256",
                   sku_id="pk-apple-apple-iphone-17-8-256", **GOOD_SPECS),
    ]
    ps.refresh_statuses(rows)
    products = [
        ps.SourceProduct("PK", "924758885", "Samsung", "Samsung Galaxy A07", "4/64", "u1", "n"),
        ps.SourceProduct("PK", "1957775261", "Apple", "Apple iPhone 17", "256GB", "u2", "n"),
        ps.SourceProduct("BD", "999", "Samsung", "Samsung Galaxy A07", "4/128", "u3", "n"),
        ps.SourceProduct("PK", "1953869960", "Samsung", "Samsung Galaxy A57 5G", "12/256", "u4", "n"),
    ]
    stats = ps.SyncStats()
    ps.merge_source(rows, products, "2026-12-01", stats)
    ps.refresh_statuses(rows)

    assert (stats.matched, stats.new_rows, stats.copied_specs) == (2, 2, 1)
    assert rows[0]["daraz_product_ids"] == "924758885"
    assert rows[1]["daraz_product_ids"] == "1957775261"  # storage-only name matched 8/256
    bd = rows[2]
    assert bd["sku_id"] == "bd-samsung-samsung-galaxy-a07-4-128"
    assert bd["spec_status"] == "auto" and bd["battery"] == "5000 mAh"
    assert rows[3]["spec_status"] == "pending"
    assert [q["model"] for q in ps.spec_queue(rows)] == ["Samsung Galaxy A57 5G"]


def test_validation_flags_scraped_prose_and_review_rows_are_not_copied():
    bad = master_row(**{**GOOD_SPECS,
                        "display_type": "LCD Color Depth (Main Display) 16M Camera Rear Camera",
                        "cpu": "Speed 2", "selfie_camera": "for selfies. Does the Galaxy A07 support fast"})
    assert set(ps.validate_specs(bad)) == {"display_type", "cpu", "selfie_camera"}
    assert ps.validate_specs(master_row(**GOOD_SPECS)) == []

    rows = [master_row(venture="PK", brand="Samsung", model="Samsung Galaxy A07", memory="4/64", **{
        **GOOD_SPECS, "cpu": "Speed 2"})]
    ps.refresh_statuses(rows)
    assert rows[0]["spec_status"] == "needs_review"
    ps.merge_source(rows, [ps.SourceProduct("BD", "1", "Samsung", "Samsung Galaxy A07", "4/128", "u", "n")],
                    "2026-12-01", ps.SyncStats())
    ps.refresh_statuses(rows)
    assert rows[1]["spec_status"] == "pending"


@pytest.mark.parametrize("column, value", [
    ("os", "realme UI Based on Android 15Packing Listrealme Note 70 USB Type-C Ca"),
    ("chipset", "UNISOC T7250 ProcessorCPU: 12nm Process, 8 Cores, Up to 1"),
    ("gpu", "Mali G57 MP1 @ 850 MHzMemory & StorageUp to 128GB StorageRAM：4GB"),
    ("gpu", "Mali-G720 MC8AI:NPU 880Display6"),
    ("cpu", "Core Count8Process Node4 nmCPU Clock Speed1 × 2"),
    ("selfie_camera", "50MP Rear: 50MP 1/1.56'' OIS+50MP 3X+8MP Ultra-wide"),
    ("colors", "Beach GoldObsidian Black"),
    ("colors", "GoldGoldGrey"),
    ("colors", "temperature sensor"),
    ("colors", "Black green Titanium Color Moonshadow Black / Malachite Green"),
])
def test_validation_flags_text_run_on_from_spec_pages(column, value):
    assert column in ps.validate_specs(master_row(**{**GOOD_SPECS, column: value}))


def test_validation_accepts_camel_case_product_names():
    row = master_row(**{**GOOD_SPECS, "display_type": "LTPO Super Retina XDR OLED, 120Hz ProMotion, HDR",
                        "selfie_camera": "12 MP TrueDepth", "charging": "40W wired; 25W MagSafe wireless",
                        "chipset": "MediaTek Helio G81", "os": "Android 15, ColorOS 15",
                        "colors": "IceSense Black, IceSense Blue"})
    assert ps.validate_specs(row) == []


def patch(**values):
    return {"brand": "Vivo", "memory": "", **GOOD_SPECS, "spec_source_urls": "https://vivo.com",
            "spec_confidence": "high", "notes": "", **values}


def test_patches_fill_every_variant_but_skip_verified_and_locked_rows():
    rows = [
        master_row(venture="PK", brand="Vivo", model="Vivo V70", memory="8/256"),
        master_row(venture="BD", brand="Vivo", model="vivo V70", memory="12/256"),
        master_row(venture="PK", brand="Vivo", model="Vivo Y05", memory="4/64", spec_status="verified"),
        master_row(venture="PK", brand="Vivo", model="Vivo Y31d", memory="6/128", locked="TRUE"),
    ]
    stats = ps.SyncStats()
    built = ps.build(rows, [], [patch(model="vivo V70"), patch(model="Vivo Y05"), patch(model="Vivo Y31d")],
                     "2026-12-03", stats)
    by_model = {(r["venture"], r["model"]): r for r in built}
    assert stats.patched_rows == 2
    assert by_model[("PK", "Vivo V70")]["spec_status"] == "auto"
    assert by_model[("BD", "vivo V70")]["battery"] == "5000 mAh"
    assert by_model[("PK", "Vivo Y05")]["battery"] == ""
    assert by_model[("PK", "Vivo Y31d")]["battery"] == ""

    again = ps.SyncStats()
    ps.build(built, [], [patch(model="vivo V70")], "2026-12-10", again)
    assert again.patched_rows == 0  # unchanged patch does not bump last_updated
    assert by_model[("PK", "Vivo V70")]["last_updated"] == "2026-12-03"


def test_bad_patch_values_and_low_confidence_stay_in_review():
    rows = [master_row(venture="PK", brand="Itel", model="Itel Power 80", memory="6/128"),
            master_row(venture="PK", brand="Itel", model="Itel City 200", memory="4/128")]
    built = ps.build(rows, [], [
        patch(brand="itel", model="itel Power 80", spec_confidence="low"),
        patch(brand="itel", model="itel City 200", display_size="big"),
    ], "2026-12-03", ps.SyncStats())
    assert {r["model"]: r["spec_status"] for r in built} == {
        "Itel City 200": "needs_review", "Itel Power 80": "needs_review"}
    assert next(r for r in built if r["model"] == "Itel City 200")["spec_issues"] == "display_size"


def test_blank_patch_cells_keep_existing_values(tmp_path):
    path = tmp_path / "patches.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ps.PATCH_COLUMNS)
        writer.writeheader()
        writer.writerow({"brand": "Vivo", "model": "Vivo V70", "charging": "90W wired", "charging_w": "90"})
    rows = [master_row(venture="PK", brand="Vivo", model="Vivo V70", memory="8/256",
                       **{**GOOD_SPECS, "charging": "fast", "charging_w": ""})]
    built = ps.build(rows, [], ps.read_patches(path), "2026-12-03", ps.SyncStats())
    assert built[0]["charging"] == "90W wired" and built[0]["charging_w"] == "90"
    assert built[0]["battery"] == GOOD_SPECS["battery"]
    assert built[0]["spec_status"] == "auto"


def test_spec_queue_lists_each_model_once_pending_first():
    rows = [
        master_row(venture="PK", brand="Samsung", model="Samsung Galaxy A07", memory="4/64",
                   **{**GOOD_SPECS, "cpu": "Speed 2"}),
        master_row(venture="PK", brand="Samsung", model="Samsung Galaxy A57 5G", memory="12/256",
                   daraz_url="https://www.daraz.pk/i1.html", first_seen="2026-12-01"),
        master_row(venture="BD", brand="Samsung", model="Samsung Galaxy A57 5G", memory="8/256",
                   first_seen="2026-12-03"),
        master_row(venture="PK", brand="Vivo", model="Vivo V70", memory="8/256", **GOOD_SPECS),
    ]
    ps.refresh_statuses(rows)
    queue = ps.spec_queue(rows)
    assert [(q["model"], q["status"]) for q in queue] == [
        ("Samsung Galaxy A57 5G", "pending"), ("Samsung Galaxy A07", "needs_review")]
    assert queue[0]["ventures"] == "BD,PK" and queue[0]["memories"] == "12/256,8/256"
    assert queue[0]["first_seen"] == "2026-12-01"
    assert queue[1]["issues"] == "cpu"


def test_repo_patch_file_has_expected_columns():
    with ps.PATCH_CSV.open(newline="", encoding="utf-8") as handle:
        assert next(csv.reader(handle)) == ps.PATCH_COLUMNS


def test_seed_from_bundle_flags_known_bad_rows():
    with ps.SEED_CSV.open(newline="", encoding="utf-8") as handle:
        rows = ps.seed_rows(csv.DictReader(handle), "2026-12-01")
    ps.refresh_statuses(rows)
    assert len(rows) == 279 and {row["venture"] for row in rows} == {"PK"}
    a07 = next(row for row in rows if row["standard_model_memory"] == "Samsung Galaxy A07 4/64")
    assert a07["spec_status"] == "needs_review"
    assert all(row["daraz_product_ids"] == "" for row in rows)


def test_unlinked_empty_rows_from_earlier_runs_are_dropped():
    rows = [
        master_row(venture="PK", brand="Samsung", model="Samsung Galaxy S", memory="26/256",
                   spec_status="pending", daraz_product_ids="1948092716"),
        master_row(venture="PK", brand="Samsung", model="Samsung Galaxy A06", memory="4/64", **GOOD_SPECS),
        master_row(venture="PK", brand="Itel", model="Itel A300", memory="6/128", locked="TRUE"),
    ]
    products = [ps.SourceProduct("PK", "1948092716", "Samsung", "Samsung Galaxy S26+", "256GB", "u", "n")]
    built = ps.build(rows, products, [], "2026-12-10", ps.SyncStats())
    assert sorted(r["standard_model_memory"] or r["model"] for r in built) == [
        "Itel A300", "Samsung Galaxy A06", "Samsung Galaxy S26+ 256GB"]


def test_5g_plus_is_the_5g_model_and_its_stray_duplicate_is_dropped():
    assert ps.model_key("Infinix HOT 70 Pro 5G+") == ps.model_key("Infinix HOT 70 Pro 5G")
    assert ps.model_key("Tecno Spark 40 Pro+") != ps.model_key("Tecno Spark 40 Pro")

    def hot70(model, **values):
        return master_row(venture="BD", brand="Infinix", model=model, memory="8/128",
                          standard_model_memory=f"{model} 8/128",
                          sku_id="bd-infinix-infinix-hot-70-pro-5g-8-128", **values)

    rows = [
        # Created by an earlier run that did not recognise "5G+"; selfie camera missing.
        hot70("Infinix HOT 70 Pro 5G+", **{**GOOD_SPECS, "selfie_camera": "", "selfie_camera_mp": ""},
              first_seen="2026-12-03", daraz_product_ids="1587201978"),
        hot70("Infinix HOT 70 Pro 5G", **GOOD_SPECS, first_seen="2026-11-01",
              daraz_product_ids="1587201978"),
    ]
    products = [ps.SourceProduct("BD", "1587201978", "Infinix", "Infinix HOT 70 Pro 5G+", "8/128", "u", "n")]
    built = ps.build(rows, products, [], "2026-12-10", ps.SyncStats())
    assert [(r["model"], r["daraz_product_ids"], r["spec_status"]) for r in built] == [
        ("Infinix HOT 70 Pro 5G", "1587201978", "auto")]
