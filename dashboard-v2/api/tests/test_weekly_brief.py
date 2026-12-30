from datetime import date

import pandas as pd

from src.services.weekly_brief import build_weekly_brief, latest_completed_sunday, normalize_brands


def review(date, brand="Samsung", product="Samsung A16", rating=5, text="Original product", country="PK"):
    return {"venture": country, "brand": brand, "created_at": date, "rating_valid": True, "rating": rating, "review_content": text, "product_name": product, "review_status": "approved", "type": "phone"}


def post(date, brand="Samsung", likes=100, country="PK", **overrides):
    value = {"country": country, "published_at": date, "brand": brand, "quality_status": "dashboard_ready", "account_type": "brand", "category": "Mobile", "platform": "Facebook", "title": "New launch.", "content_summary": "New launch announced. More detail follows.", "account_name": brand, "source_url": f"https://example.com/{brand}/{date}", "likes": likes}
    value.update(overrides)
    return value


def test_weekly_brief_uses_monday_to_sunday_cycle_and_rules_only_outputs():
    consumer = pd.DataFrame([
        review("2026-11-09", rating=5), review("2026-11-10", rating=2, text="Late delivery and bad packaging"),
        review("2026-11-11", brand="Redmi", product="Redmi Note 14"), review("2026-11-02"),
        review("2026-11-12", brand="OPPO", country="BD"), {**review("2026-11-13"), "review_status": "rejected"},
    ])
    social = pd.DataFrame([
        post("2026-11-10T00:00:00Z", brand="Samsung; Xiaomi", likes=12000),
        post("2026-11-11T00:00:00Z", brand="Samsung", likes=50), post("2026-11-04T00:00:00Z", brand="Samsung", likes=10),
        {**post("2026-11-12T00:00:00Z"), "quality_status": "needs_review"},
    ])
    result = build_weekly_brief(consumer, social, country="PK", week="2026-W46")
    assert result["country"] == "PK"
    assert result["week"] == {"iso": "2026-W46", "start": "2026-11-09", "end": "2026-11-15"}
    assert result["totals"]["reviews"] == 3
    assert result["totals"]["reviews_prev"] == 1
    assert result["totals"]["posts"] == 2
    assert sum(item["count"] for item in result["daily_reviews"]) == 3
    assert result["display_mode"] == "count"
    assert result["brands"][0]["name"] == "Samsung"
    assert result["brands"][0]["top_posts"][0]["likes"] == 12000
    assert any(item["name"] == "Xiaomi" and item["reviews"] == 1 for item in result["brands"])
    assert all("status" not in item for item in result["brands"])
    assert result["coverage"][0]["count"] == 2
    # 2 reviews with 1 negative and a one-post gain are too small to call a risk or an opportunity.
    assert result["executive"] == []
    assert result["movers"][0]["name"] == "Samsung"


def test_adjacent_cycles_do_not_share_boundary_dates():
    consumer = pd.DataFrame([review("2026-11-08"), review("2026-11-09")])
    social = pd.DataFrame([post("2026-11-08T00:00:00Z"), post("2026-11-09T00:00:00Z")])

    result = build_weekly_brief(consumer, social, week="2026-W46")

    assert len(result["daily_reviews"]) == 7
    assert result["totals"]["reviews"] == 1
    assert result["totals"]["reviews_prev"] == 1
    assert result["totals"]["posts"] == 1
    assert result["totals"]["posts_prev"] == 1


def test_market_news_excludes_brand_and_product_posts():
    consumer = pd.DataFrame([review("2026-11-09")])
    social = pd.DataFrame([post("2026-11-10T00:00:00Z"), post("2026-11-11T00:00:00Z", brand="", account_type="media", category="Policy", title="New tax policy.", content_summary="New tax policy was announced.")])
    result = build_weekly_brief(consumer, social, week="2026-W46")
    assert len(result["market"]) == 1
    assert result["market"][0]["category"] == "Policy"


def test_brand_normalization_expands_multibrand_and_parent_brands():
    assert normalize_brands("Samsung; Redmi; POCO; Samsung") == ["samsung", "xiaomi"]


def test_latest_completed_sunday_only_rolls_forward_on_monday():
    assert latest_completed_sunday(date(2026, 11, 30)) == date(2026, 11, 29)
    assert latest_completed_sunday(date(2026, 12, 1)) == date(2026, 11, 29)
    assert latest_completed_sunday(date(2026, 11, 29)) == date(2026, 11, 22)


def test_historical_week_keeps_newer_completed_weeks_available():
    consumer = pd.DataFrame([review("2026-11-02")])
    social = pd.DataFrame([post("2026-11-02T00:00:00Z")])

    result = build_weekly_brief(
        consumer,
        social,
        week="2026-W45",
        today=date(2026, 11, 30),
    )

    assert [item["iso"] for item in result["available_weeks"][:4]] == [
        "2026-W48",
        "2026-W47",
        "2026-W46",
        "2026-W45",
    ]


def test_risk_needs_enough_reviews_and_a_negative_rate_above_the_week():
    week = ["2026-11-10"] * 10
    consumer = pd.DataFrame(
        [review(day, brand="Samsung", rating=5) for day in week]
        + [review("2026-11-10", brand="Samsung", rating=1, text="Screen stopped working")]
        + [review(day, brand="realme", product="realme C75", rating=rating, text=text) for day, rating, text in [
            ("2026-11-10", 1, "Call audio is bad"), ("2026-11-11", 2, ""), ("2026-11-11", 5, "Good"),
            ("2026-11-12", 3, "Okay for the price"), ("2026-11-12", 5, "Fine"),
        ]]
        + [review("2026-11-12", brand="vivo", product="vivo Y31", rating=1, text="Bad")] * 2
    )
    social = pd.DataFrame([post("2026-11-10T00:00:00Z")])
    result = build_weekly_brief(consumer, social, week="2026-W46")
    # 3★ is not negative: 1 Samsung + 2 realme + 2 vivo
    assert result["totals"]["negative"] == 5
    risk = result["executive"][0]
    # vivo has 2 of 2 negative but too few reviews; realme has 2 of 5 (40%) against 5 of 18
    assert risk["label"] == "RISK" and risk["key"] == "realme"
    assert "2 of 5 reviews were 1–2★ (40%), against 28% across all brands" in risk["what_changed"]
    # the review with words is quoted, not the empty one
    assert "Call audio is bad" in risk["detail"]


def test_mis_tapped_one_star_with_praise_is_not_negative():
    consumer = pd.DataFrame([
        {**review("2026-11-10", brand="Xiaomi", product="Xiaomi Pad 7", rating=1, text="Performance:Best Battery Life:Superb"), "rating_sentiment_mismatch": True},
        {**review("2026-11-10", brand="Xiaomi", product="Xiaomi Pad 7", rating=2, text=""), "rating_sentiment_mismatch": False},
    ])
    result = build_weekly_brief(consumer, pd.DataFrame([post("2026-11-10T00:00:00Z")]), week="2026-W46")
    xiaomi = next(item for item in result["brands"] if item["name"] == "Xiaomi")
    assert xiaomi["negative"] == 1
    assert '""' not in xiaomi["highlight"] and "Superb" not in xiaomi["highlight"]


def test_small_posting_changes_are_not_reported():
    consumer = pd.DataFrame([review("2026-11-02")])
    social = pd.DataFrame(
        [post("2026-11-03T00:00:00Z", brand="Infinix")] * 2
        + [post("2026-11-04T00:00:00Z", brand="OPPO")] * 16 + [post("2026-11-10T00:00:00Z", brand="OPPO")] * 8
    )
    result = build_weekly_brief(consumer, social, week="2026-W46")
    highlights = {item["name"]: item["highlight"] for item in result["brands"]}
    assert "Posting" not in highlights["Infinix"]  # 0 from 2
    assert "Posting halved (8, from 16)." in highlights["OPPO"]


def test_market_items_are_about_phones_and_not_repeated():
    def news(day, title, summary, account="Pro_pakistani"):
        return post(day, brand="", account_type="News / Media", category="Regulation", title=title, content_summary=summary, account_name=account)
    social = pd.DataFrame([
        news("2026-11-10T00:00:00Z", "Used phone imports jump", "Pakistan's used smartphone imports jumped from 1,434 units in July to 98,383 in October."),
        news("2026-11-11T00:00:00Z", "Used phone imports soar", "Pakistan's used phone imports jumped from 1,434 units in July to 98,383 in October 2026.", account="PhoneWorld"),
        news("2026-11-11T00:00:00Z", "Huawei HBM design", "Huawei is preparing a new high-bandwidth memory design for AI chips."),
        news("2026-11-12T00:00:00Z", "Laptop scheme", "The Chief Minister kicked off a laptop and scholarship distribution event."),
        news("2026-11-12T00:00:00Z", "Operator update", "banglalink.digital reports a Bangladesh market development involving mobile services."),
        news("2026-11-13T00:00:00Z", "PTA tax cut", "PTA lowers the registration tax on handsets under $100."),
    ])
    result = build_weekly_brief(pd.DataFrame([review("2026-11-10")]), social, week="2026-W46")
    assert [item["summary"][:20] for item in result["market"]] == ["Pakistan's used smar", "PTA lowers the regis"]


def test_market_items_carry_the_full_text_for_the_detail_panel():
    def news(day, title, summary, content):
        return post(day, brand="", account_type="News / Media", category="Regulation", title=title, content_summary=summary, content=content)
    survey = "PTA finished its telecom survey in Sindh. Coverage gaps were found.\n\nOperators &amp; dealers must fix them."
    social = pd.DataFrame([
        news("2026-11-11T00:00:00Z", "Coverage gaps were found.", "PTA finished its telecom survey in Sindh.", survey),
        news("2026-11-12T00:00:00Z", "Handset tax cut - PhoneWorld", "The registration tax falls in January.", "The registration tax falls in January. Importers expect lower prices."),
        news("2026-11-13T00:00:00Z", "5G auction", "Bangladesh sets the spectrum auction date.", "নিলামের তারিখ ঘোষণা"),
        news("2026-11-14T00:00:00Z", "", "Smartphone assembly rose. Exports did not.", float("nan")),
    ])
    items = build_weekly_brief(pd.DataFrame([review("2026-11-10")]), social, week="2026-W46")["market"]
    assert [(item["heading"], item["intro"], item["body"]) for item in items] == [
        # the title is only a sentence of the post, so the post's own opening is the heading
        ("PTA finished its telecom survey in Sindh.", "", "Coverage gaps were found.\n\nOperators & dealers must fix them."),
        ("Handset tax cut - PhoneWorld", "", "The registration tax falls in January. Importers expect lower prices."),
        ("5G auction", "Bangladesh sets the spectrum auction date.", "নিলামের তারিখ ঘোষণা"),
        ("Smartphone assembly rose.", "", "Exports did not."),
    ]


def test_quoted_negative_review_carries_its_comment_id():
    consumer = pd.DataFrame(
        [{**review("2026-11-10", brand="vivo", rating=5), "comment_id": ""}] * 5
        + [{**review("2026-11-10", brand="realme", product="realme C75", rating=5), "comment_id": ""}] * 3
        + [{**review("2026-11-10", brand="realme", product="realme C75", rating=1, text="Call audio is bad"), "comment_id": f"PK-0000{i}"} for i in (1, 2)]
    )
    result = build_weekly_brief(consumer, pd.DataFrame([post("2026-11-10T00:00:00Z")]), week="2026-W46")
    realme = next(item for item in result["brands"] if item["key"] == "realme")
    assert "realme C75 1★ (PK-00001)" in realme["highlight"]
    assert "PK-00001" in result["executive"][0]["detail"]
