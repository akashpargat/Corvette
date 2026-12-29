import json
import os

from crawler.models import Listing
from crawler.store import merge


def _l(vin, price, source="cars_com", **kw):
    return Listing(source=source, source_name=source, url=f"https://{source}/{vin}", title="2023 McLaren Artura",
                   vin=vin, price=price, mileage=5000, year=2023, location="Dallas, TX", **kw).finalize()


def _report(ok=("cars_com",)):
    return {"started_at": "t", "seconds": 1, "sources": [{"source": s, "status": "ok", "count": 1} for s in ok]}


def test_merge_new_then_drop_then_removed(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    p = merge(d, [_l("SBM16AEA5PW000001", 180000), _l("SBM16AEA5PW000002", 170000)], _report())
    assert p["summary"]["active"] == 2 and set(p["changes"]["new"]) == {"SBM16AEA5PW000001", "SBM16AEA5PW000002"}
    assert p["summary"]["cheapest_clean_price"] == 170000
    # same VIN from two sites, one cheaper -> price is the min, both offers kept
    p = merge(d, [_l("SBM16AEA5PW000001", 175000), _l("SBM16AEA5PW000001", 172000, source="carfax")], _report(("cars_com", "carfax")))
    car = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000001")
    assert car["price"] == 172000 and len(car["offers"]) == 2 and car["last_price_change"]["delta"] == -8000
    assert "SBM16AEA5PW000001" in p["changes"]["price_drop"]
    # 000002 missing once: still active
    car2 = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000002")
    assert car2["status"] == "active" and car2["missing_runs"] == 1
    # missing three runs in a row -> removed
    merge(d, [_l("SBM16AEA5PW000001", 172000)], _report())
    p = merge(d, [_l("SBM16AEA5PW000001", 172000)], _report())
    car2 = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000002")
    assert car2["status"] == "removed"
    # files exist
    for n in ("listings.json", "history.json", "runs.json", "market.json"):
        assert os.path.exists(os.path.join(d, n))
    hist = json.load(open(os.path.join(d, "history.json")))
    assert [h["p"] for h in hist["SBM16AEA5PW000001"]] == [180000, 172000, 172000] or hist["SBM16AEA5PW000001"][-1]["p"] == 172000


def test_source_failure_does_not_remove_cars(tmp_path):
    d = str(tmp_path)
    merge(d, [_l("SBM16AEA5PW000009", 165000)], _report())
    # cars_com failed today; car not seen -> must not count as missing
    p = merge(d, [], {"started_at": "t", "seconds": 1, "sources": [{"source": "cars_com", "status": "blocked", "count": 0}]})
    car = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000009")
    assert car["status"] == "active" and car.get("missing_runs", 0) == 0


def test_brief_builds_from_merged_data(tmp_path):
    from crawler.brief import build
    d = str(tmp_path)
    merge(d, [_l("SBM16AEA5PW000001", 180000), _l("SBM16AEA5PW000002", 170000)], _report())
    subject, body = build(d)
    assert "Supercar Hunt" in subject and "TOP 10 CHEAPEST" in body
    assert "$170,000" in body and body.index("$170,000") < body.index("$180,000")
    assert "NEW" in body and "1 ok" in body


def test_vinless_card_joins_vin_group_by_url_and_outlier_price_ignored(tmp_path):
    d = str(tmp_path)
    vin = _l("SBM16AEA5PW000777", 315000, source="autotrader")
    vin.url = "https://www.autotrader.com/cars-for-sale/vehicle/1?x=1"
    card = Listing(source="autotempest", source_name="AutoTempest", url="https://www.autotrader.com/cars-for-sale/vehicle/1?aff=atempest",
                   title="2026 McLaren Artura", price=161498).finalize()
    p = merge(d, [vin, card], _report(("autotrader", "autotempest")))
    assert len([r for r in p["listings"] if r["status"] == "active"]) == 1
    car = p["listings"][0]
    assert car["key"] == "SBM16AEA5PW000777" and car["price"] == 315000 and len(car["offers"]) == 2


def test_vinless_card_joins_by_mileage_and_price_fingerprint(tmp_path):
    d = str(tmp_path)
    vin = _l("SBM16AEA0PW000718", 155985, source="carfax")
    vin.mileage = 14948
    card = Listing(source="cars_com", source_name="Cars.com", url="https://www.cars.com/vehicledetail/abc/",
                   title="2023 McLaren Artura", price=155985, mileage=14948, year=2023).finalize()
    other = Listing(source="cars_com", source_name="Cars.com", url="https://www.cars.com/vehicledetail/def/",
                    title="2023 McLaren Artura", price=189000, mileage=2100, year=2023).finalize()
    p = merge(d, [vin, card, other], _report(("carfax", "cars_com")))
    active = [r for r in p["listings"] if r["status"] == "active"]
    assert len(active) == 2
    joined = next(r for r in active if r["key"] == "SBM16AEA0PW000718")
    assert sorted(joined["sources"]) == ["carfax", "cars_com"]


def test_aggregator_offer_never_sets_price_when_a_real_source_exists(tmp_path):
    d = str(tmp_path)
    a = _l("SBM16AEA5PW000555", 249900, source="autotrader")
    b = Listing(source="autotempest", source_name="AutoTempest", url="https://www.autotrader.com/cars-for-sale/vehicle/x",
                title="2025 McLaren Artura Spider", price=155985, year=2025, mileage=5000).finalize()
    a.url = "https://www.autotrader.com/cars-for-sale/vehicle/x"
    p = merge(d, [a, b], _report(("autotrader", "autotempest")))
    car = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000555")
    assert car["price"] == 249900 and len(car["offers"]) == 2


def test_url_keyed_row_that_learned_its_vin_folds_into_the_vin_row(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEAXPW001732"
    # yesterday's state: the same car twice, once under its VIN and once under a Cars.com URL hash that carries the VIN
    prev = {"listings": [
        {"key": vin, "vin": vin, "source": "autotrader", "url": "https://www.autotrader.com/cars-for-sale/vehicle/1", "price": 164158,
         "mileage": 12670, "year": 2023, "target": "artura", "country": "US", "status": "active", "first_seen": "2026-09-14", "last_seen": "2026-09-17",
         "sources": ["autotrader"], "offers": [{"source": "autotrader", "url": "https://www.autotrader.com/cars-for-sale/vehicle/1", "price": 164158, "seen": "2026-09-17"}],
         "title_status": "clean", "title_notes": ["CARFAX clean"]},
        {"key": "cars_com:c3e098108f0a", "vin": vin, "source": "cars_com", "url": "https://www.cars.com/vehicledetail/abc/", "price": 164383,
         "mileage": 12670, "year": 2023, "target": "artura", "country": "US", "status": "active", "first_seen": "2026-09-13", "last_seen": "2026-09-17",
         "sources": ["cars_com"], "offers": [{"source": "cars_com", "url": "https://www.cars.com/vehicledetail/abc/", "price": 164383, "seen": "2026-09-17"}],
         "title_status": "unknown"},
    ]}
    os.makedirs(d, exist_ok=True)
    json.dump(prev, open(os.path.join(d, "listings.json"), "w"))
    json.dump({vin: [{"d": "2026-09-14", "p": 164733}, {"d": "2026-09-17", "p": 164158}],
               "cars_com:c3e098108f0a": [{"d": "2026-09-13", "p": 165183}]}, open(os.path.join(d, "history.json"), "w"))
    fresh_vin = _l(vin, 164158, source="autotrader")
    fresh_vin.url = "https://www.autotrader.com/cars-for-sale/vehicle/1"
    card = Listing(source="cars_com", source_name="Cars.com", url="https://www.cars.com/vehicledetail/abc/", title="Used 2023 McLaren Artura",
                   price=164383, mileage=12670, year=2023).finalize()
    p = merge(d, [fresh_vin, card], _report(("autotrader", "cars_com")))
    active = [r for r in p["listings"] if r["status"] == "active"]
    assert [r["key"] for r in active] == [vin]
    car = active[0]
    assert car["price"] == 164158 and car["first_seen"] == "2026-09-13" and car["title_status"] == "clean"
    assert set(car["sources"]) == {"autotrader", "cars_com"}
    hist = json.load(open(os.path.join(d, "history.json")))
    assert "cars_com:c3e098108f0a" not in hist and hist[vin][0] == {"d": "2026-09-13", "p": 165183}
    assert car["key"] not in p["changes"]["new"]


def test_group_joined_by_yesterdays_url_keeps_the_vin_key(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-10-01", "2026-10-02", "2026-10-03"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA3PW001443"
    a = _l(vin, 179900, source="autotrader")
    a.url = "https://www.autotrader.com/cars-for-sale/vehicle/2"
    card = Listing(source="cars_com", source_name="Cars.com", url="https://www.cars.com/vehicledetail/xyz/", title="Used 2023 McLaren Artura",
                   price=179985, mileage=5000, year=2023).finalize()
    merge(d, [a, card], _report(("autotrader", "cars_com")))
    # next day only the VIN-less Cars.com card shows up; it joins the VIN row by URL and must stay keyed by the VIN
    card2 = Listing(source="cars_com", source_name="Cars.com", url="https://www.cars.com/vehicledetail/xyz/", title="Used 2023 McLaren Artura",
                    price=179985, mileage=5000, year=2023).finalize()
    p = merge(d, [card2], _report(("autotrader", "cars_com")))
    active = [r for r in p["listings"] if r["status"] == "active"]
    assert [r["key"] for r in active] == [vin] and active[0]["vin"] == vin
    # Cars.com still asks what it did yesterday: Autotrader dropping out is not a price rise
    assert vin not in p["changes"]["price_up"] and vin not in p["changes"]["new"]
    # and the day after, still one row
    p = merge(d, [card2], _report(("autotrader", "cars_com")))
    assert [r["key"] for r in p["listings"] if r["status"] == "active"] == [vin]


def test_aggregator_only_prices_follow_yesterdays_reliable_price(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA7PW001588"
    dupont = _l(vin, 247900, source="dupont")
    merge(d, [dupont], _report(("dupont",)))
    # next day duPont's card has no price and two AutoTempest cards disagree (one absorbed a neighbour's price)
    dupont2 = _l(vin, None, source="dupont")
    cards = [Listing(source="autotempest", source_name="AutoTempest", url=f"https://www.cars.com/vehicledetail/x/?aff=atempest&n={i}",
                     title="2023 McLaren Artura", price=p, mileage=5179, year=2023, vin=vin).finalize() for i, p in enumerate((169980, 247900))]
    p = merge(d, [dupont2] + cards, _report(("dupont", "autotempest")))
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 247900 and car["price_confirmed"] is False and vin not in p["changes"]["price_drop"]
    # a single aggregator price within 15% of yesterday's is accepted as a drop
    card = Listing(source="autotempest", source_name="AutoTempest", url="https://www.cars.com/vehicledetail/x/?aff=atempest",
                   title="2023 McLaren Artura", price=239900, mileage=5179, year=2023, vin=vin).finalize()
    p = merge(d, [dupont2, card], _report(("dupont", "autotempest")))
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 239900 and vin in p["changes"]["price_drop"]


def test_race_car_is_never_a_candidate(tmp_path):
    d = str(tmp_path)
    race = Listing(source="ebay", source_name="eBay Motors", url="https://www.ebay.com/itm/188951499356", title="2023 McLaren Artura GT4 Race Car",
                   price=280411, mileage=0, year=2023, listing_type="private").finalize()
    p = merge(d, [race], _report(("ebay",)))
    car = p["listings"][0]
    assert car["trim"] == "GT4" and car["candidate"] is False and car["rankable"] is False


def test_failed_reliable_source_is_carried_and_its_price_kept(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA5PW001931"
    cpo = _l(vin, 160699, source="mclaren_preowned")
    merge(d, [cpo], _report(("mclaren_preowned", "autotempest")))
    # next day McLaren CPO comes back empty and only an AutoTempest card (slightly different price) sees the car
    card = Listing(source="autotempest", source_name="AutoTempest", url="https://www.cars.com/vehicledetail/x/?aff=atempest",
                   title="2023 McLaren Artura", price=161498, mileage=5000, year=2023, vin=vin).finalize()
    rep = {"started_at": "t", "seconds": 1, "sources": [{"source": "mclaren_preowned", "status": "empty", "count": 0},
                                                       {"source": "autotempest", "status": "ok", "count": 1}]}
    p = merge(d, [card], rep)
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert set(car["sources"]) == {"autotempest", "mclaren_preowned"}
    assert car["price"] == 160699 and car["rankable"] is True and vin not in p["changes"]["price_up"]


def test_page_level_price_repeated_across_cars_is_ignored(tmp_path):
    d = str(tmp_path)
    fresh = []
    for i, (vin, real) in enumerate((("SBM16AEA0TW004326", 298800), ("SBM16AEA7TW004663", 307700), ("SBM16BEAXTW004095", 314250))):
        a = _l(vin, real, source="autotrader"); a.url = f"https://www.autotrader.com/cars-for-sale/vehicle/{i}"
        k = _l(vin, real, source="kbb"); k.url = f"https://www.kbb.com/cars-for-sale/vehicle/{i}"
        ds = _l(vin, 202609, source="dealer_sites"); ds.url = f"https://motorcarsofatlanta.com/for-sale/{vin.lower()}"
        fresh += [a, k, ds]
    p = merge(d, fresh, _report(("autotrader", "kbb", "dealer_sites")))
    prices = {r["key"]: r["price"] for r in p["listings"]}
    assert prices == {"SBM16AEA0TW004326": 298800, "SBM16AEA7TW004663": 307700, "SBM16BEAXTW004095": 314250}


def test_lone_low_price_does_not_beat_two_agreeing_sources(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA0RW002116"
    a = _l(vin, 178900, source="autotrader"); a.url = "https://www.autotrader.com/cars-for-sale/vehicle/791698351"
    k = _l(vin, 178900, source="kbb"); k.url = "https://www.kbb.com/cars-for-sale/vehicle/791698351"
    e = _l(vin, 125230, source="ebay"); e.url = "https://www.ebay.com/itm/377519321862"
    p = merge(d, [a, k, e], _report(("autotrader", "kbb", "ebay")))
    car = p["listings"][0]
    assert car["price"] == 178900 and car["price_low_unconfirmed"] == 125230 and car["price_high"] == 178900
    # a small disagreement (under 10%) still takes the lowest real price
    e.price = 172000
    p = merge(d, [a, k, e], _report(("autotrader", "kbb", "ebay")))
    assert p["listings"][0]["price"] == 172000 and p["listings"][0]["price_low_unconfirmed"] is None


def test_three_cars_a_dealer_really_prices_the_same_keep_their_price(tmp_path):
    d = str(tmp_path)
    fresh = []
    for i, vin in enumerate(("SBM16BEA6SW003170", "SBM16BEA2SW003389", "SBM16BEA9SW003079")):
        a = _l(vin, 249449, source="autotrader"); a.url = f"https://www.autotrader.com/cars-for-sale/vehicle/{i}"
        k = _l(vin, 249449, source="kbb"); k.url = f"https://www.kbb.com/cars-for-sale/vehicle/{i}"
        fresh += [a, k]
    p = merge(d, fresh, _report(("autotrader", "kbb")))
    assert [r["price"] for r in p["listings"]] == [249449, 249449, 249449]


def test_single_source_outlier_below_yesterday_keeps_the_price_aggregators_still_show(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA7PW001588"
    du = _l(vin, 246500, source="dupont")
    merge(d, [du], _report(("dupont", "autotempest")))
    du2 = _l(vin, 202612, source="dupont")
    card = Listing(source="autotempest", source_name="AutoTempest", url="https://www.cars.com/vehicledetail/x/?aff=atempest",
                   title="2023 McLaren Artura", price=246500, mileage=5000, year=2023, vin=vin).finalize()
    p = merge(d, [du2, card], _report(("dupont", "autotempest")))
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 246500 and car["price_low_unconfirmed"] == 202612 and vin not in p["changes"]["price_drop"]


def test_price_far_under_market_is_kept_but_not_ranked():
    from crawler.scoring import score_all
    rows = [{"key": f"k{i}", "target": "artura", "price": 170000 + i * 2000, "mileage": 5000 + i * 500, "year": 2023, "candidate": True,
             "rankable": True, "status": "active", "listing_type": "dealer", "condition": "used"} for i in range(12)]
    rows.append({"key": "lease", "target": "artura", "price": 82570, "mileage": 750, "year": 2023, "candidate": True, "rankable": True,
                 "status": "active", "listing_type": "dealer", "condition": "new"})
    score_all(rows)
    bad = [r for r in rows if r["key"] == "lease"][0]
    assert bad["price_suspect"] is True and bad["rankable"] is False
    assert not any(r["price_suspect"] for r in rows if r["key"] != "lease")


def test_auction_relayed_by_an_aggregator_is_never_ranked(tmp_path):
    d = str(tmp_path)
    card = Listing(source="autotempest", source_name="AutoTempest", title="2018 Lamborghini Huracan LP 580-2 Spyder",
                   url="https://carsandbids.com/auctions/9QL5oRvD/2018-lamborghini-huracan-lp-580-2-spyder?utm_source=autotempest",
                   price=135000, mileage=39500, year=2018, listing_type="dealer").finalize()
    cb = Listing(source="carsandbids", source_name="Cars & Bids", title="2018 Lamborghini Huracan LP 580-2 Spyder",
                 url="https://carsandbids.com/auctions/9QL5oRvD/2018-lamborghini-huracan-lp-580-2-spyder",
                 price=135000, mileage=39500, year=2018, listing_type="auction").finalize()
    from crawler.models import set_target
    set_target("huracan")
    card.target = cb.target = "huracan"
    p = merge(d, [card, cb], _report(("autotempest", "carsandbids")))
    set_target("artura")
    rows = [r for r in p["listings"] if r["status"] == "active"]
    assert rows and all(r["listing_type"] == "auction" and not r["rankable"] for r in rows)


def test_blocked_source_keeps_its_last_offer_so_the_price_does_not_flip(tmp_path):
    d = str(tmp_path)
    vin = "ZHWUR2ZF8JLA08805"
    both = ("autotrader", "truecar")
    merge(d, [_l(vin, 185224, source="autotrader"), _l(vin, 184999, source="truecar")], _report(both))
    # TrueCar blocked today: its $184,999 offer still counts, so no fake $225 rise
    rep = {"started_at": "t", "seconds": 1, "sources": [{"source": "autotrader", "status": "ok", "count": 1},
                                                       {"source": "truecar", "status": "blocked", "count": 0}]}
    p = merge(d, [_l(vin, 185224, source="autotrader")], rep)
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 184999 and vin not in p["changes"]["price_up"]
    assert {o["source"] for o in car["offers"]} == set(both)
    # TrueCar back with the same price: no fake drop either
    p = merge(d, [_l(vin, 185224, source="autotrader"), _l(vin, 184999, source="truecar")], _report(both))
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 184999 and vin not in p["changes"]["price_drop"]


def test_blocked_source_offer_dropped_once_a_visible_source_reprices(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA6PW001503"
    both = ("autotrader", "truecar")
    merge(d, [_l(vin, 151379, source="autotrader"), _l(vin, 152374, source="truecar")], _report(both))
    # TrueCar blocked and Autotrader raised the price: yesterday's TrueCar price is stale
    rep = {"started_at": "t", "seconds": 1, "sources": [{"source": "autotrader", "status": "ok", "count": 1},
                                                       {"source": "truecar", "status": "blocked", "count": 0}]}
    p = merge(d, [_l(vin, 157432, source="autotrader")], rep)
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 157432 and "truecar" in car["sources"]


def test_second_crawl_same_day_does_not_count_another_miss(tmp_path, monkeypatch):
    d = str(tmp_path)
    day = {"d": "2026-11-13"}
    monkeypatch.setattr("crawler.store.today", lambda: day["d"])
    merge(d, [_l("SBM16AEA5PW000001", 180000), _l("SBM16AEA5PW000002", 170000)], _report())
    day["d"] = "2026-11-14"
    for _ in range(3):   # three crawls on one day, car 000002 missing from all of them
        p = merge(d, [_l("SBM16AEA5PW000001", 180000)], _report())
    car2 = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000002")
    assert car2["status"] == "active" and car2["missing_runs"] == 1


def test_source_blocked_for_one_target_only_still_counts_as_blocked(tmp_path):
    d = str(tmp_path)
    vin = "ZHWUR2ZF8JLA08805"
    hur = lambda price, source: Listing(source=source, source_name=source, url=f"https://{source}/{vin}", title="2018 Lamborghini Huracan",
                                        vin=vin, price=price, mileage=44495, year=2018, location="Houston, TX", target="huracan").finalize()
    rep = lambda tc: {"started_at": "t", "seconds": 1, "sources": [
        {"source": "autotrader", "status": "ok", "count": 1, "target": "huracan"},
        {"source": "truecar", "status": "ok", "count": 1, "target": "artura"},
        {"source": "truecar", "status": tc, "count": 1, "target": "huracan"}]}
    merge(d, [hur(185224, "autotrader"), hur(184999, "truecar")], rep("ok"))
    # TrueCar fine for Artura but captcha'd for Huracán: its Huracán offer must carry
    p = merge(d, [hur(185224, "autotrader")], rep("blocked"))
    car = [r for r in p["listings"] if r["key"] == vin][0]
    assert car["price"] == 184999 and "truecar" in car["sources"]


def test_second_crawl_same_day_keeps_the_days_changes_against_yesterday(tmp_path, monkeypatch):
    d = str(tmp_path)
    day = {"d": "2026-11-13"}
    monkeypatch.setattr("crawler.store.today", lambda: day["d"])
    merge(d, [_l("SBM16AEA5PW000001", 180000), _l("SBM16AEA5PW000002", 170000)], _report())
    day["d"] = "2026-11-14"
    merge(d, [_l("SBM16AEA5PW000001", 175000), _l("SBM16AEA5PW000002", 170000), _l("SBM16AEA5PW000003", 190000)], _report())
    # re-crawl the same afternoon: 000001 cut again, nothing else moved
    p = merge(d, [_l("SBM16AEA5PW000001", 172000), _l("SBM16AEA5PW000002", 170000), _l("SBM16AEA5PW000003", 190000)], _report())
    assert "SBM16AEA5PW000003" in p["changes"]["new"]
    assert p["changes"]["price_drop"] == ["SBM16AEA5PW000001"]
    car = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000001")
    assert car["last_price_change"]["from"] == 180000 and car["last_price_change"]["delta"] == -8000


def test_recorded_auction_sale_is_not_erased_by_a_card_without_its_price(tmp_path):
    from crawler.store import record_sales
    d = str(tmp_path)
    url = "https://carsandbids.com/auctions/rwyW5DEx/2016-lamborghini-huracan-lp610-4-spyder"
    def sale(price, sold):
        return Listing(source="carsandbids", source_name="Cars & Bids", url=url, title="2016 Lamborghini Huracan LP610-4 Spyder",
                       year=2016, price=price, listing_type="sold", extra={"sold": sold, "ended": "2026-01-13"}).finalize()
    record_sales(d, [sale(223000, True)])
    out = record_sales(d, [sale(None, False)])
    assert out[0]["price"] == 223000 and out[0]["sold"] is True


def test_one_sources_placeholder_price_on_cars_years_apart_is_ignored(tmp_path):
    d = str(tmp_path)
    def dp(vin, year):
        return Listing(source="dupont", source_name="duPont REGISTRY", url=f"https://dupont/{vin}", title=f"{year} McLaren Artura",
                       vin=vin, price=202702, mileage=12000, year=year, location="West Chicago, IL").finalize()
    real = _l("SBM16AEA5PW000009", 189000, source="autotrader")
    cars = [("SBM16AEA5HW000001", 2017), ("SBM16AEA5PW000002", 2023), ("SBM16AEA5TW000003", 2026)]
    p = merge(d, [dp(v, y) for v, y in cars] + [real], _report(("dupont", "autotrader")))
    by = {r["key"]: r for r in p["listings"]}
    assert sorted(by[v]["year"] for v, _ in cars) == [2017, 2023, 2026]
    assert all(by[v]["price"] is None for v, _ in cars)
    assert by["SBM16AEA5PW000009"]["price"] == 189000
    assert p["summary"]["cheapest_clean_price"] == 189000


def test_car_seen_by_the_morning_crawl_is_not_missed_by_the_afternoon_one(tmp_path):
    d = str(tmp_path)
    merge(d, [_l("SBM16AEA5PW000001", 180000), _l("SBM16AEA5PW000002", 170000)], _report())
    p = merge(d, [_l("SBM16AEA5PW000001", 180000)], _report())   # same day, 000002 not in this run
    car2 = next(r for r in p["listings"] if r["key"] == "SBM16AEA5PW000002")
    assert car2["status"] == "active" and car2.get("missing_runs", 0) == 0


def test_lone_high_dealer_price_does_not_push_out_the_price_four_sources_agree_on(tmp_path):
    d = str(tmp_path)
    vin = "SBM16AEA2PW001420"
    offers = []
    for src in ("autotrader", "kbb", "carfax", "ebay"):
        o = _l(vin, 154977, source=src); o.url = f"https://{src}/listing/793753649"; offers.append(o)
    dealer = _l(vin, 288425, source="dealer_sites"); dealer.url = "https://dealer.example/vdp/SBM16AEA2PW001420"
    p = merge(d, offers + [dealer], _report(("autotrader", "kbb", "carfax", "ebay", "dealer_sites")))
    car = p["listings"][0]
    assert car["price"] == 154977 and car["price_high"] == 288425


def test_cheaper_source_coming_and_going_is_not_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "ZHWUC1ZF3FLA02008"
    def at(p):
        a = _l(vin, p, source="autotrader"); a.url = "https://www.autotrader.com/cars-for-sale/vehicle/793404926"; return a
    def kb(p):
        k = _l(vin, p, source="kbb"); k.url = "https://www.kbb.com/cars-for-sale/vehicle/793404926"; return k
    cf = _l(vin, 215372, source="carfax"); cf.url = "https://www.carfax.com/vehicle/ZHWUC1ZF3FLA02008"
    rep = _report(("autotrader", "kbb", "carfax"))
    merge(d, [at(219995), kb(219995)], rep)
    # CARFAX shows up cheaper: the car's price is the lowest ask, but nobody repriced it
    p = merge(d, [at(219995), kb(219995), cf], rep)
    car = p["listings"][0]
    assert car["price"] == 215372 and vin not in p["changes"]["price_drop"] and car["last_price_change"] is None
    # and CARFAX missing again is not a rise
    p = merge(d, [at(219995), kb(219995)], rep)
    assert p["listings"][0]["price"] == 219995 and vin not in p["changes"]["price_up"]
    # a real cut on a source seen both days still counts
    p = merge(d, [at(209995), kb(209995)], rep)
    assert vin in p["changes"]["price_drop"] and p["listings"][0]["last_price_change"]["delta"] == -10000


def test_duplicate_aggregator_cards_do_not_turn_a_source_swap_into_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-07", "2026-12-08", "2026-12-09"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA4PW002004"
    def offer(src, p, n=""):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}{n}"; return o
    base = lambda: [offer("autotrader", 178949), offer("kbb", 178949),
                    offer("autotempest", 165578, "a"), offer("autotempest", 179999, "b")]
    rep = _report(("autotrader", "kbb", "autotempest", "cargurus"))
    merge(d, base() + [offer("cargurus", 177950)], rep)
    # CarGurus drops out: Autotrader/KBB unchanged, AutoTempest still shows both its cards
    p = merge(d, base(), rep)
    assert p["listings"][0]["price"] == 178949 and vin not in p["changes"]["price_up"]
    # and comes back
    p = merge(d, base() + [offer("cargurus", 177950)], rep)
    assert p["listings"][0]["price"] == 177950 and vin not in p["changes"]["price_drop"]


def test_a_price_already_asked_yesterday_is_not_a_change_when_no_source_is_seen_both_days(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-21", "2026-12-22", "2026-12-23"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA9TW004373"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    rep = _report(("autotrader", "cargurus", "classic_com"))
    merge(d, [offer("cargurus", 220921), offer("classic_com", 219900)], rep)
    p = merge(d, [offer("cargurus", 220921), offer("classic_com", 219900)], rep)
    # CarGurus and CLASSIC.COM drop out, Autotrader shows the price CLASSIC.COM already asked
    p = merge(d, [offer("autotrader", 219900)], rep)
    car = p["listings"][0]
    assert car["price"] == 219900 and vin not in p["changes"]["price_drop"]
    # a price nobody asked yesterday is still a real cut
    days2 = iter(["2026-12-24"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days2))
    p = merge(d, [offer("truecar", 215000)], _report(("autotrader", "truecar")))
    assert vin in p["changes"]["price_drop"]


def test_cargurus_flipping_between_page_variants_is_not_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA8PW000661"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    all_ok = _report(("autotrader", "cargurus", "kbb"))
    merge(d, [offer("autotrader", 166998)], all_ok)
    # CarGurus shows its low variant: the price is now its ask, but the dealer did not reprice
    p = merge(d, [offer("autotrader", 166998), offer("cargurus", 166449)], all_ok)
    assert p["listings"][0]["price"] == 166449 and vin not in p["changes"]["price_drop"]
    # its high variant: back to Autotrader's price, not a rise
    p = merge(d, [offer("autotrader", 166998), offer("cargurus", 168114)], all_ok)
    assert p["listings"][0]["price"] == 166998 and vin not in p["changes"]["price_up"]
    # low variant again, Autotrader blocked, KBB still at the dealer's price: not a cut
    p = merge(d, [offer("cargurus", 166449), offer("kbb", 166998)], _report(("cargurus", "kbb")))
    assert p["listings"][0]["price"] == 166449 and vin not in p["changes"]["price_drop"]
    # the dealer really cuts it: every source moves
    p = merge(d, [offer("autotrader", 160000), offer("cargurus", 159451), offer("kbb", 160000)], all_ok)
    assert vin in p["changes"]["price_drop"]


def test_cargurus_alone_flipping_back_to_an_earlier_ask_is_not_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "ZHWUC2ZF2HLA08214"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    ok = _report(("autotrader", "cargurus"))
    merge(d, [offer("autotrader", 229995), offer("cargurus", 219995)], ok)
    p = merge(d, [offer("autotrader", 229995), offer("cargurus", 221245)], ok)
    assert vin not in p["changes"]["price_up"]
    # Autotrader blocked: its ask is still carried, and CarGurus back on $219,995 is not a cut
    p = merge(d, [offer("cargurus", 219995)], _report(("cargurus",)))
    car = p["listings"][0]
    assert car["price"] == 219995 and vin not in p["changes"]["price_drop"]
    assert "autotrader" in {o["source"] for o in car["offers"]}
    # a number CarGurus has not asked before is a real cut
    p = merge(d, [offer("cargurus", 209995)], _report(("cargurus",)))
    assert vin in p["changes"]["price_drop"]


def test_an_offer_carried_from_an_earlier_day_is_not_yesterdays_ask(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-20", "2026-12-25", "2026-12-26"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA2PW001918"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    merge(d, [offer("autotrader", 161894), offer("kbb", 162389)], _report(("autotrader", "kbb")))
    # KBB blocked: its Dec 20 ask stays on file
    merge(d, [offer("autotrader", 161894)], _report(("autotrader",)))
    # KBB back at Autotrader's price, Autotrader blocked, CarGurus shows its low variant
    p = merge(d, [offer("kbb", 161894), offer("cargurus", 160500)], _report(("kbb", "cargurus")))
    assert p["listings"][0]["price"] == 160500 and vin not in p["changes"]["price_drop"]


def test_a_steady_source_back_at_its_ask_after_a_cargurus_only_day_is_not_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "ZHWUR1ZF3GLA05278"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    merge(d, [offer("autotrader", 260213)], _report(("autotrader",)))
    merge(d, [offer("autotrader", 260213)], _report(("autotrader",)))
    # Autotrader blocked: only CarGurus' low page variant was seen
    merge(d, [offer("cargurus", 259800)], _report(("cargurus",)))
    # Autotrader back at the ask it held all along, CarGurus up but without the car: the dealer did not reprice
    p = merge(d, [offer("autotrader", 260213)], _report(("autotrader", "cargurus")))
    car = p["listings"][0]
    assert car["price"] == 260213 and vin not in p["changes"]["price_up"]


def test_a_steady_source_back_at_a_new_ask_after_a_cargurus_only_day_is_a_price_change(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-26", "2026-12-27", "2026-12-28"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "ZHWUR1ZF3GLA05278"
    def offer(src, p):
        o = _l(vin, p, source=src); o.url = f"https://{src}/listing/{vin}"; return o
    merge(d, [offer("autotrader", 260213)], _report(("autotrader",)))
    merge(d, [offer("cargurus", 259800)], _report(("cargurus",)))
    p = merge(d, [offer("autotrader", 255000)], _report(("autotrader", "cargurus")))
    assert vin in p["changes"]["price_drop"]


def test_a_source_that_comes_back_short_does_not_count_a_miss(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter([f"2026-12-{n:02d}" for n in range(1, 12)])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    def rep(count):
        return {"started_at": "t", "seconds": 1, "sources": [{"source": "carfax", "target": "artura", "status": "ok", "count": count}]}
    a = _l("SBM16AEA0PW000001", 160000, source="carfax")
    b = _l("SBM16AEA0PW000002", 390000, source="carfax")
    for _ in range(4):                       # a normal week: both cars, ~44 results
        merge(d, [a, b], rep(44))
    for _ in range(3):                       # page two fails: 24 results, car b missing
        p = merge(d, [a], rep(24))
    car_b = next(r for r in p["listings"] if r["key"] == b.vin)
    assert car_b["status"] == "active" and car_b.get("missing_runs", 0) == 0
    for _ in range(3):                       # a full run without it: now it is gone
        p = merge(d, [a], rep(44))
    car_b = next(r for r in p["listings"] if r["key"] == b.vin)
    assert car_b["status"] == "removed"


def test_cad_label_comes_from_the_offer_that_set_the_price(tmp_path):
    d = str(tmp_path)
    vin = "ZHWCC1ZF8FLA00816"
    def ca(src, cad):
        return Listing(source=src, source_name=src, url=f"https://{src}/{vin}", title="2015 Lamborghini Huracan", vin=vin,
                       price=cad, currency="CAD", country="CA", mileage=83844, year=2015, location="Toronto, ON",
                       target="huracan").finalize()
    p = merge(d, [ca("cargurus_ca", 228885), ca("autotrader_ca", 218888)], _report(("cargurus_ca", "autotrader_ca")))
    car = p["listings"][0]
    assert car["price_local"] == 218888 and car["price"] == min(o["price"] for o in car["offers"])


def test_dealer_site_msrp_then_marketplace_price_is_a_new_car_not_a_cut(tmp_path, monkeypatch):
    d = str(tmp_path)
    days = iter(["2026-12-16", "2026-12-17", "2026-12-18"])
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEA3PW001779"
    rep = _report(("dealer_sites", "autotrader", "kbb"))
    def o(src, p):
        x = _l(vin, p, source=src); x.url = f"https://{src}/v/{vin}"; return x
    merge(d, [o("dealer_sites", 263160)], rep)
    merge(d, [o("dealer_sites", 263160)], rep)
    p = merge(d, [o("dealer_sites", 165000), o("autotrader", 165000), o("kbb", 165000)], rep)
    car = p["listings"][0]
    assert car["price"] == 165000 and vin not in p["changes"]["price_drop"] and vin in p["changes"]["new"]
    assert [h["p"] for h in car["price_history"]] == [165000]


def test_a_source_that_dropped_the_car_long_ago_does_not_stick_to_it(tmp_path, monkeypatch):
    d = str(tmp_path)
    dates = ["2026-11-20", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14"]
    days = iter(dates)
    monkeypatch.setattr("crawler.store.today", lambda: next(days))
    vin = "SBM16AEAXPW001505"
    def o(src, p=145100):
        x = _l(vin, p, source=src); x.url = f"https://{src}/v/{vin}"; return x
    def rep(ok, blocked=()):
        return {"started_at": "t", "seconds": 1, "sources": [{"source": s, "target": "artura", "status": "ok", "count": 1} for s in ok]
                + [{"source": s, "target": "artura", "status": "blocked", "count": 0} for s in blocked]}
    merge(d, [o("autotrader", 159000)], rep(["autotrader", "edmunds"]))                  # Nov: on Autotrader
    merge(d, [o("edmunds")], rep(["edmunds"], blocked=["autotrader"]))                    # back on Edmunds, Autotrader blocked
    p = merge(d, [o("edmunds")], rep(["edmunds"], blocked=["autotrader"]))
    assert "autotrader" not in p["listings"][0]["sources"]
    for _ in range(3):                                                                     # Autotrader runs, Edmunds blocked
        p = merge(d, [], rep(["autotrader"], blocked=["edmunds"]))
    assert p["listings"][0]["status"] == "active"
