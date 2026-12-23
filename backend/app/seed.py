from .db import *
# Original fictional stores, fictional users, realistic illustrative prices.
CATEGORIES=[
("Fruits & vegetables","🥬",["Tomato","Potato","Onion","Carrot","Banana","Apple","Orange","Capsicum","Cucumber","Spinach"],"500 g",75),
("Dairy & breakfast","🥛",["Milk","Curd","Paneer","Butter","Cheese","Yogurt","Oats","Muesli","Cream","Lassi"],"500 g/ml",95),
("Milk & eggs","🥚",["Toned Milk","Full Cream Milk","Eggs","Organic Eggs","Skimmed Milk","Buffalo Milk","Soy Milk","Almond Milk","Quail Eggs","Flavoured Milk"],"1 pack",95),
("Atta rice & dal","🍚",["Wheat Atta","Basmati Rice","Toor Dal","Moong Dal","Chana Dal","Masoor Dal","Urad Dal","Poha","Rava","Millet"],"1 kg",145),
("Cooking oils & ghee","🫙",["Sunflower Oil","Groundnut Oil","Mustard Oil","Rice Bran Oil","Coconut Oil","Olive Oil","Ghee","Sesame Oil","Canola Oil","Cooking Blend"],"500 ml/g",220),
("Masalas & spices","🌶️",["Turmeric","Chilli Powder","Cumin","Coriander","Garam Masala","Cardamom","Black Pepper","Cinnamon","Cloves","Fennel"],"100 g",95),
("Snacks & munchies","🍿",["Potato Chips","Namkeen","Popcorn","Makhana","Banana Chips","Mixture","Crackers","Murukku","Trail Mix","Nachos"],"150 g",65),
("Cold drinks & juices","🧃",["Orange Juice","Mango Juice","Apple Juice","Lemon Soda","Cola","Ginger Ale","Coconut Water","Fruit Punch","Iced Tea","Soda Water"],"500 ml",75),
("Tea & coffee","☕",["Black Tea","Green Tea","Instant Coffee","Filter Coffee","Herbal Tea","Masala Tea","Lemon Tea","Chai Blend","Decaf Coffee","Coffee Beans"],"100 g",180),
("Bakery & biscuits","🍞",["Bread","Rusk","Cookies","Digestive Biscuits","Buns","Croissant","Cake","Brown Bread","Pav","Multigrain Bread"],"1 pack",75),
("Ice cream","🍦",["Vanilla Ice Cream","Chocolate Ice Cream","Mango Ice Cream","Kulfi","Strawberry Ice Cream","Butterscotch","Pista Ice Cream","Frozen Yogurt","Ice Pops","Choco Bar"],"1 pack",110),
("Frozen foods","🧊",["Frozen Peas","Frozen Corn","French Fries","Veg Nuggets","Paratha","Spring Rolls","Veg Momos","Frozen Berries","Frozen Spinach","Hash Browns"],"400 g",165),
("Chocolates & sweets","🍫",["Dark Chocolate","Milk Chocolate","Chocolate Bar","Laddoo","Halwa","Soan Papdi","Jaggery","Candy","Toffee","Gulab Jamun"],"100 g",90),
("Personal care","🧴",["Soap","Shampoo","Toothpaste","Handwash","Bodywash","Deodorant","Hair Oil","Toothbrush","Talc","Face Wash"],"1 pack",125),
("Beauty","🌸",["Moisturizer","Sunscreen","Lip Balm","Face Serum","Face Pack","Cleanser","Toner","Kajal","Conditioner","Hand Cream"],"1 pack",210),
("Household essentials","🏠",["Tissue","Kitchen Towel","Aluminium Foil","Cling Wrap","Garbage Bags","Matches","Candles","Napkins","Zip Bags","Air Freshener"],"1 pack",95),
("Cleaning supplies","🧽",["Dishwash Liquid","Floor Cleaner","Detergent","Scrub Pad","Glass Cleaner","Toilet Cleaner","Disinfectant","Laundry Bar","Mop Refill","Surface Wipes"],"1 pack",150),
("Baby care","🍼",["Baby Wipes","Baby Soap","Baby Lotion","Baby Shampoo","Diapers","Baby Powder","Baby Oil","Bibs","Baby Wash","Baby Towel"],"1 pack",230),
("Pet care","🐾",["Dog Food","Cat Food","Pet Treats","Pet Shampoo","Litter","Chew Toy","Pet Bowl","Bird Feed","Pet Wipes","Fish Food"],"1 pack",245),
("Stationery","✏️",["Notebook","Pencil","Pen","Eraser","Sharpener","Glue","Ruler","Highlighter","Marker","Sticky Notes"],"1 pack",60),
("Kitchen essentials","🍽️",["Spoon","Fork","Reusable Cup","Storage Box","Steel Bowl","Tea Strainer","Peeler","Spatula","Bottle","Plate"],"1 pack",145),
("Electronics accessories","🔌",["USB Cable","Charger","Earphones","Battery","Phone Stand","Cable Clip","Adapter","Screen Wipe","LED Bulb","Extension Cord"],"1 pack",250),
("Organic products","🌱",["Organic Rice","Organic Atta","Organic Honey","Organic Dal","Organic Tea","Organic Oats","Organic Jaggery","Organic Quinoa","Organic Chia","Organic Millet"],"500 g",220),
("Dry fruits & nuts","🥜",["Almonds","Cashews","Raisins","Pistachios","Walnuts","Dates","Figs","Peanuts","Pumpkin Seeds","Sunflower Seeds"],"200 g",230),
("Meat & seafood","🍗",["Chicken Breast","Chicken Curry Cut","Chicken Drumsticks","Fish Fillet","Prawns","Fresh Fish","Chicken Mince","Mutton","Fish Steaks","Seafood Mix"],"500 g",280)]
AREAS=[("Gachibowli",17.4401,78.3489),("Kondapur",17.4601,78.3647),("Madhapur",17.4483,78.3915),("Kukatpally",17.4948,78.3996),("HITEC City",17.4435,78.3772),("Miyapur",17.4967,78.3614),("Manikonda",17.4063,78.3756),("Banjara Hills",17.4156,78.4347),("Jubilee Hills",17.4325,78.4078),("Secunderabad",17.4399,78.4983),("Ameerpet",17.4375,78.4482)]
NAMES=["Fresh Grove","Green Harvest","Daily Pantry","Urban Orchard","Happy Harvest","Prime Pantry","Neighbourhood Fresh","Metro Greens","Good Grain","Garden Lane","Sunrise Grocer","Market Meadow","Everyday Mart","Golden Leaf","Harvest House","City Basket","Orchard Express","Fresh Avenue","Little Farm","Nature Pantry","Capital Cart","Neighborhood Harvest","Basket Junction","Morning Meadow","Green Terrace","Market Grove","Daily Orchard","Grocery Lane","Fresh Courtyard","Harvest Corner"]
def seed():
    with db(True) as c:
        if one(c,"SELECT id FROM users LIMIT 1"): return
        p=password_hash("Demo@12345")
        def user(id,email,name,role):
            c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(id,email,name,role,p))
        user("admin","admin@dealbasket.demo","Demo Administrator","admin")
        for i in range(50):
            user(f"c{i}", "customer@dealbasket.demo" if i==0 else f"customer{i}@dealbasket.demo",f"Customer {i+1}","customer")
        for i in range(30):
            user(f"v{i}","vendor@dealbasket.demo" if i==0 else f"vendor{i}@dealbasket.demo",NAMES[i]+" Owner","vendor")
            user(f"r{i}","delivery@dealbasket.demo" if i==0 else f"delivery{i}@dealbasket.demo",f"Rider {i+1}","delivery")
            area,lat,lon=AREAS[i%len(AREAS)]; lat+=(i//len(AREAS))*.002; lon-=(i//len(AREAS))*.002
            c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(f"s{i}",f"v{i}",NAMES[i],area,lat,lon,15,1900+(i%5)*500,0,round(4.2+(i%len(AREAS))*.1,1),50+i*11,1,1))
            c.execute("INSERT INTO rider_state VALUES(?,?,?,?)",(f"r{i}",1,lat,lon))
        c.execute("INSERT INTO addresses VALUES(?,?,?,?,?,?)",("a0","c0","Home","Demo address, Gachibowli, Hyderabad",17.4401,78.3489))
        import random
        rng=random.Random(2026)
        choices={}
        for i in range(30):
            # Shared demo packs for comparison, plus varied offers in each store.
            pinned={0,2,40,41,100,101,200,240,241} if i<3 else {0,40,240}
            total=17 if i<20 else 16
            choices[i]=pinned|set(rng.sample(sorted(set(range(1000))-pinned),total-len(pinned)))
        j=0
        for cat,(name,icon,items,pack,base) in enumerate(CATEGORIES,1):
            c.execute("INSERT INTO categories VALUES(?,?,?)",(cat,name,icon))
            for item in items:
                for variant in (0,1,2,3):
                    pid=f"p{j}"; size=pack if variant==0 else f"Value pack ({variant+1} × {pack})"; brand="DealBasket Select"
                    mrp=(base+(((j//4)*7)%35))*100*(variant+1)
                    c.execute("INSERT INTO products VALUES(?,?,?,?,?,?)",(pid,cat,item,brand,size,f"Illustrative demo product: {item}, {size}."))
                    for i in range(30):
                        # All products available in first three stores; other stores carry a subset.
                        if j not in choices[i] and (j+i)%4!=0: continue
                        percent=10+(j+i*3)%31 if j in choices[i] else 0
                        price=mrp*(100-percent)//100
                        kind="PERCENTAGE"
                        if percent:
                            if variant==1 and (j+i)%2==0: kind="BOGO";price=mrp//2
                            elif variant==2 and (j+i)%2==0: kind="BUY2GET1";price=mrp*2//3
                            elif variant==3: kind="QUANTITY"
                            else: kind=("PERCENTAGE","FLAT","FLASH","CLEARANCE","FESTIVAL","STORE_EXCLUSIVE")[(j+i)%6]
                        expires=now()+86400*(1 if kind=="FLASH" else 365)
                        c.execute("INSERT INTO listings VALUES(?,?,?,?,?,?,?,?,?,?,?)",(f"l{i}-{j}",f"s{i}",pid,mrp,price,30+(j+i)%60,now()-86400,expires,1,kind,variant+1))
                    j+=1
        for i in range(100):
            customer=f"c{1+i%49}"; store=f"s{i%30}"; rider=f"r{i%30}"; lid=f"l{i%30}-{(i*3)%1000}"
            line=one(c,"SELECT l.*,p.name,p.pack FROM listings l JOIN products p ON p.id=l.product_id WHERE l.id=?",(lid,))
            if not line: line=one(c,"SELECT l.*,p.name,p.pack FROM listings l JOIN products p ON p.id=l.product_id WHERE l.store_id=? LIMIT 1",(store,))
            st=one(c,"SELECT * FROM stores WHERE id=?",(store,)); total=line["price"]+st["fee"]; t=now()-86400*(i%30+1)
            parent=f"DB-DEMO-{i:03}"; oid=parent+"-A"
            c.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",(parent,customer,total,"SIMULATED",t,"seed-"+str(i),"seed"))
            c.execute("INSERT INTO payments VALUES(?,?,?,?,?)",("pay-"+parent,parent,total,"CAPTURED",0))
            c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(oid,parent,store,customer,rider,"DELIVERED",line["price"],st["fee"],total,line["mrp"]-line["price"],"Demo Hyderabad address",st["lat"],st["lon"],"ASAP",0,35,"000000",t))
            c.execute("INSERT INTO order_items VALUES(?,?,?,?,?,?,?)",(oid,line["id"],line["name"],line["pack"],1,line["price"],line["mrp"]))
            history(c,oid,"DELIVERED","seed")
        print("Seeded 30 stores, 1000 products, 500 active offers, 25 categories, 50 customers, 30 riders, 100 historical orders.")
