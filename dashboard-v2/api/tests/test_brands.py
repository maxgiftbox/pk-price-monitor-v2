from src.domain.brands import brand_key, canonical_brand, is_operator


def test_every_spelling_of_a_brand_maps_to_one_name():
    assert {canonical_brand(v) for v in ["HONOR", "Honor", "honor "]} == {"HONOR"}
    assert {canonical_brand(v) for v in ["Tecno", "TECNO"]} == {"TECNO"}
    assert {canonical_brand(v) for v in ["Itel", "ITEL", "itel"]} == {"itel"}
    assert {canonical_brand(v) for v in ["XIAOMI", "Xiaomi", "Redmi", "POCO"]} == {"Xiaomi"}
    assert {canonical_brand(v) for v in ["Oppo", "OPPO"]} == {"OPPO"}
    assert {canonical_brand(v) for v in ["Vivo", "VIVO"]} == {"vivo"}
    assert {canonical_brand(v) for v in ["Nubia", "ZTE Nubia"]} == {"nubia"}
    assert brand_key("Redmi") == "xiaomi"


def test_unknown_and_missing_values():
    assert canonical_brand("Lava  Mobiles") == "Lava Mobiles"
    assert canonical_brand(None) == ""
    assert canonical_brand("nan") == ""


def test_operators_are_not_phone_brands():
    assert canonical_brand("grameenphone") == "Grameenphone"
    assert all(is_operator(v) for v in ["Jazz", "Zong", "Telenor", "Ufone", "Grameenphone", "Banglalink", "Robi", "Airtel"])
    assert not any(is_operator(v) for v in ["Samsung", "Redmi", "vivo"])
