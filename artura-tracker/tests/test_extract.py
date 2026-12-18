from crawler.extract import find_jsonld, vehicles_from_jsonld, find_script_json, parse_json_prefix
from crawler.sources.base import listings_from_jsonld, listings_from_vin_cards

HTML = '''<html><head>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Car","name":"2023 McLaren Artura Performance",
"vehicleIdentificationNumber":"SBM16AEA5PW000777","mileageFromOdometer":{"@type":"QuantitativeValue","value":"4,120","unitCode":"SMI"},
"vehicleModelDate":"2023","color":"Vega Blue","offers":{"@type":"Offer","price":"179995","priceCurrency":"USD","url":"https://dealer.example/vdp/777","itemCondition":"https://schema.org/UsedCondition"}}</script>
<script>window.__BONNET_DATA__={"inventory":{"1":{"vin":"SBM16AEA5PW000888","model":"Artura","year":2024,"pricingDetail":{"salePrice":199000}}}};</script>
</head><body><div class="card">2024 McLaren Artura Spider $205,900 1,200 mi. VIN: SBM16AEA5PW000999 <a href="/used/999">view</a></div></body></html>'''


def test_jsonld_vehicle():
    v = vehicles_from_jsonld(find_jsonld(HTML))
    assert v and v[0]["vin"] == "SBM16AEA5PW000777" and v[0]["price"] == 179995 and v[0]["mileage"] == 4120
    ls = listings_from_jsonld(HTML, "t", "T", "https://dealer.example/")
    assert ls[0].url == "https://dealer.example/vdp/777" and ls[0].condition == "used" and ls[0].trim == "Performance"


def test_script_json_and_vin_cards():
    data = find_script_json(HTML, "window.__BONNET_DATA__")
    assert data["inventory"]["1"]["vin"] == "SBM16AEA5PW000888"
    cards = listings_from_vin_cards(HTML, "t", "T", "https://dealer.example/")
    vins = {c.vin for c in cards}
    assert "SBM16AEA5PW000999" in vins
    c = next(x for x in cards if x.vin == "SBM16AEA5PW000999")
    assert c.price == 205900 and c.mileage == 1200 and c.trim == "Spider" and c.url.endswith("/used/999")


def test_sold_vehicle_cards_are_skipped():
    # McLaren Chicago's sold-vehicles page: "Sold" sits where the price goes
    html = '''<html><body>
<div class="card"><h3>2023 McLaren Artura TechLux</h3><div>5,692 mi</div><div>Mileage</div>
<div>Sold</div><div>Price</div><div>SBM16AEA8PW001972</div></div>
</body></html>'''
    assert listings_from_vin_cards(html, "t", "T", "https://dealer.example/") == []


def test_jamesedition_cards_outside_north_america_are_dropped():
    from crawler.sources.jamesedition import outside_north_america
    uk = "1 | / 42 | View 42 photos | $167,400 | 2022 McLaren Artura | Blackburn, United Kingdom | Other, 104.0g CO2/km | Contact"
    de = "1 | / 19 | View 19 photos | $194,847 | McLaren Artura | Hamburg, Germany | Contact"
    mc = "$292,434 | 2025 McLaren Artura | Monaco, Monaco | Contact"
    us = "1 | / 20 | View 20 photos | $149,659 | 2023 McLaren Artura | Jacksonville, FL, United States | Contact"
    fl = "$348,900 | 2019 Lamborghini Huracan | Lake park, fl 33403 | Contact"
    ca = "$219,995 | 2017 Lamborghini Huracan | Toronto, ON | Contact"
    assert outside_north_america(uk) and outside_north_america(de) and outside_north_america(mc)
    assert not any(outside_north_america(d) for d in (us, fl, ca, "", "View 3 photos | Contact"))


def test_vin_in_a_lowercase_url_slug_is_found():
    from crawler.models import Listing
    l = Listing(source="classic_com", source_name="CLASSIC.COM",
                url="https://www.classic.com/veh/2025-mclaren-artura-spider-sbm16bea4sw003409-n8qekbW",
                title="2025 McLaren Artura Spider", price=229900).finalize()
    assert l.vin == "SBM16BEA4SW003409"
