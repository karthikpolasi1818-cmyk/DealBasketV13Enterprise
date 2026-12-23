"""Google Maps web-service adapter; key stays on the backend. No Places content cache."""
import os
import httpx

class MapsUnavailable(Exception): pass

def enabled():
    return bool(os.getenv("DEALBASKET_MAPS_KEY","").strip())

def key():
    value=os.getenv("DEALBASKET_MAPS_KEY","").strip()
    if not value: raise MapsUnavailable("Live lookup is disabled. Configure DEALBASKET_MAPS_KEY in the backend terminal.")
    return value

def _data(method,url,**kwargs):
    try:
        with httpx.Client(timeout=12.0) as client:
            response=client.request(method,url,**kwargs)
            if response.status_code!=200: raise MapsUnavailable("Maps provider rejected the request. Check the enabled APIs, key restrictions and billing.")
            return response.json()
    except (httpx.HTTPError,ValueError):
        raise MapsUnavailable("Maps provider is temporarily unavailable.") from None

# Provider-approved Table A types; one query per category, 20 results each.
SHOP_GROUPS={
 "groceries":("Grocery & supermarkets",["supermarket","grocery_store","asian_grocery_store","convenience_store","general_store","hypermarket","discount_supermarket","market","food_store","farmers_market","health_food_store"]),
 "fresh":("Produce, meat & fish",["farmers_market","butcher_shop","food_store"]),
 "bakery":("Bakeries & sweets",["bakery","bagel_shop","donut_shop","ice_cream_shop","dessert_shop","tea_store"]),
 "food":("Restaurants & cafés",["restaurant","cafe","coffee_shop","meal_takeaway"]),
 "electronics":("Electronics & mobile",["electronics_store","cell_phone_store"]),
 "fashion":("Fashion & footwear",["clothing_store","shoe_store","sportswear_store","womens_clothing_store","thrift_store"]),
 "home":("Home, hardware & furniture",["home_goods_store","furniture_store","hardware_store","home_improvement_store","building_materials_store","garden_center"]),
 "beauty":("Beauty & cosmetics",["cosmetics_store","beauty_salon","hair_care"]),
 "health":("Pharmacies & wellness",["pharmacy","health_food_store"]),
 "books":("Books, stationery, gifts & toys",["book_store","gift_shop","toy_store"]),
 "pet":("Pet stores",["pet_store"]),
 "sports":("Sports & bicycles",["sporting_goods_store","bicycle_store"]),
 "general":("General shops, malls & wholesale",["department_store","general_store","discount_store","shopping_mall","warehouse_store","wholesaler","store","flea_market"]),
 "jewelry":("Jewellery & accessories",["jewelry_store"]),
 "flowers":("Flowers & garden",["florist","garden_center"]),
 "auto":("Auto parts & tyre shops",["auto_parts_store","tire_shop"]),
 "services":("Local services",["laundry","hair_salon","car_repair","locksmith"])
}
# The default broad lookup makes one call; expanded scan makes distinct category calls.
RETAIL_TYPES={k:v[1] for k,v in SHOP_GROUPS.items()}
RETAIL_TYPES["all"]=list(dict.fromkeys(["store","restaurant","cafe","pharmacy","shopping_mall","bakery","florist","laundry","hair_salon","car_repair"]+[t for k in ("groceries","electronics","fashion","home","beauty","books","pet","sports","jewelry","auto","general","fresh","bakery","food","health","flowers","services") for t in RETAIL_TYPES[k]]))[:50]
def shop_group(primary,types=()):
    # Prefer specialist labels over generic "store" / "food_store".
    for t in (primary,*types):
        if t in ("store","market","food_store"): continue
        for k,(_,ts) in SHOP_GROUPS.items():
            if t in ts:return k
    return "general"

def nearby(lat,lon,radius,shop_type="all"):
    types=RETAIL_TYPES.get(shop_type)
    if not types: raise ValueError("Unsupported shop type")
    data=_data("POST","https://places.googleapis.com/v1/places:searchNearby",
        headers={"X-Goog-Api-Key":key(),"X-Goog-FieldMask":"places.id,places.displayName,places.formattedAddress,places.location,places.businessStatus,places.attributions,places.primaryType,places.types"},
        json={"includedTypes":types,"maxResultCount":20,
              "rankPreference":"DISTANCE","locationRestriction":{"circle":{"center":{"latitude":lat,"longitude":lon},"radius":radius*1000}}})
    return data.get("places",[])

def geocode(address=None,lat=None,lon=None):
    params={"key":key()}
    if address: params["address"]=address
    else: params["latlng"]=f"{lat},{lon}"
    data=_data("GET","https://maps.googleapis.com/maps/api/geocode/json",params=params)
    if data.get("status")=="ZERO_RESULTS": return []
    if data.get("status")!="OK": raise MapsUnavailable("Address lookup failed. Check Geocoding API access and billing.")
    return [{"label":r["formatted_address"],"lat":r["geometry"]["location"]["lat"],"lon":r["geometry"]["location"]["lng"],"place_id":r.get("place_id")} for r in data.get("results",[])[:5]]


def route_seconds(origin,destination):
    """Traffic-aware two-wheeler road estimate; no distance-based fallback."""
    def waypoint(point):
        return {"location":{"latLng":{"latitude":point[0],"longitude":point[1]}}}
    data=_data("POST","https://routes.googleapis.com/directions/v2:computeRoutes",
        headers={"X-Goog-Api-Key":key(),"X-Goog-FieldMask":"routes.duration,routes.distanceMeters"},
        json={"origin":waypoint(origin),"destination":waypoint(destination),"travelMode":"TWO_WHEELER","routingPreference":"TRAFFIC_AWARE","computeAlternativeRoutes":False})
    try:
        duration=data["routes"][0]["duration"]
        seconds=float(duration.removesuffix("s"))
        if not duration.endswith("s") or not 0<=seconds<=86400:raise ValueError()
        return seconds
    except (KeyError,IndexError,TypeError,ValueError,AttributeError):
        raise MapsUnavailable("No valid two-wheeler road estimate returned.") from None
