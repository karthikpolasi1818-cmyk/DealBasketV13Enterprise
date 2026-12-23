"""Fictional specialty shop catalogs. Only runs in demo mode; never fabricate live stores."""
from .db import *
from .seed import AREAS
# Name, existing categories, optional original demo products (name, category, pack, price in minor INR units).
SHOP_DEMOS={
 "groceries":("Corner Grocery",[1,2,3,4,5,6],[]),
 "fresh":("Fresh Produce & Fish",[1,25],[]),
 "bakery":("Sunrise Bakery",[10,13],[]),
 "food":("Neighbourhood Cafe",[10,8,9],[]),
 "electronics":("Circuit Mobile & Electronics",[22],[]),
 "fashion":("Thread & Sole Fashion",[],[("Cotton T-shirt","Clothing & footwear","1 piece",39900),("Canvas sneakers","Clothing & footwear","1 pair",79900),("Everyday cotton socks","Clothing & footwear","3 pairs",14900)]),
 "home":("Nest Home & Hardware",[16,17,21,22],[]),
 "beauty":("Bloom Beauty",[14,15],[]),
 "health":("Care Wellness Supplies",[14,18],[]),
 "books":("Paper Trail Stationery",[20],[]),
 "pet":("Paws & Whiskers",[19],[]),
 "sports":("Playground Sports",[],[("Badminton racket","Sports supplies","1 piece",69900),("Tennis ball","Sports supplies","3 pack",19900),("Yoga mat","Sports supplies","1 mat",49900)]),
 "general":("Everyday Variety Store",[6,7,14,16,20],[]),
 "jewelry":("Little Trinkets",[],[("Fashion earrings","Fashion accessories","1 pair",19900),("Beaded bracelet","Fashion accessories","1 piece",14900)]),
 "flowers":("Garden & Flowers",[],[("Seasonal flower bouquet","Flowers & gardening","1 bunch",29900),("Indoor plant pot","Flowers & gardening","1 piece",19900)]),
 "auto":("Roadside Auto Accessories",[],[("Microfiber cleaning cloth","Auto accessories","1 piece",12900),("Car phone holder","Auto accessories","1 piece",39900)]),
 "services":("Neighbourhood Laundry Supplies",[17],[])
}
def seed_specialty():
    if REAL_MODE:return
    with db(True) as c:
        # Tag legacy fictional supermarkets without altering their catalogs.
        c.execute("INSERT OR IGNORE INTO store_profiles SELECT id,'groceries' FROM stores WHERE id GLOB 's[0-9]*' AND vendor_id GLOB 'v[0-9]*'")
        if one(c,"SELECT id FROM stores WHERE id='demo-special-groceries-0'"):return
        # Reuse the seeded password hash; no production accounts are created.
        seeded=one(c,"SELECT password FROM users WHERE id='v0'")
        if not seeded:return
        for i,(group,(name,cats,new_products)) in enumerate(SHOP_DEMOS.items()):
            for branch,(area,lat,lon) in enumerate((AREAS[0],AREAS[3],AREAS[9])):
                sid=f"demo-special-{group}-{branch}";vid="vendor-"+sid
                c.execute("INSERT OR IGNORE INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(vid,f"{group}{branch}@dealbasket.demo",name+" Owner","vendor",seeded["password"]))
                c.execute("INSERT OR IGNORE INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(sid,vid,name+" · "+area,area,lat+.001*((i%5)-2),lon+.001*((i//5)-1),15,1900+i%4*500,0,4.2,0,1,1))
                c.execute("INSERT OR IGNORE INTO store_profiles VALUES(?,?)",(sid,group))
                products=[]
                for cat in cats:
                    products+=many(c,"SELECT p.id, min(l.mrp) mrp FROM products p JOIN listings l ON l.product_id=p.id WHERE p.category_id=? GROUP BY p.id ORDER BY p.id LIMIT 10",(cat,))
                for j,(item,category,pack,price) in enumerate(new_products):
                    c.execute("INSERT OR IGNORE INTO categories(name,icon) VALUES(?,?)",(category,""))
                    cat=one(c,"SELECT id FROM categories WHERE name=?",(category,))["id"]
                    pid=f"demo-special-product-{group}-{j}"
                    c.execute("INSERT OR IGNORE INTO products VALUES(?,?,?,?,?,?)",(pid,cat,item,"DealBasket Select",pack,"Illustrative demo product"))
                    products.append({"id":pid,"mrp":price})
                for j,p in enumerate(products):
                    price=p["mrp"]*(90 if j%3==0 else 100)//100
                    c.execute("INSERT OR IGNORE INTO listings VALUES(?,?,?,?,?,?,?,?,?,?,?)",(sid+"-"+p["id"],sid,p["id"],p["mrp"],price,24,now()-86400,now()+365*86400,1,"PERCENTAGE",1))
