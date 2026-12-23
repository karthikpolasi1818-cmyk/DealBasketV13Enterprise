const vm=require("vm"),fs=require("fs"),assert=require("assert");
const source=fs.readFileSync(process.argv[2],"utf8");
async function run(withLocation,launch=false,broken=false){
 const handlers={},history=[];
 const root={dataset:{},innerHTML:"",addEventListener:(k,v)=>{handlers[k]=v;}};
 const item={shop_group:"groceries",matched_store_count:2,is_lowest_price:true,comparison_scope:"supermarkets",savings_vs_highest_paise:500,id:"l1",name:"Milk",brand:"Partner brand",pack:"1 L",store_name:"Partner Market",stock:4,price:6500,mrp:6500,on_offer:false,distance:1,store_id:"p1",image_url:"",category_id:1};
 const offer={...item,id:"l2",name:"Rice",price:8000,mrp:10000,on_offer:true,discount_pct:20,category_id:2};
 const store={shop_group:"groceries",id:"p1",name:"Partner Market",area:"Actual partner address",available:2,fee:1000,rating:0,offers:1,open:true,distance:1};
 const other={place_id:"some-place",shop_group:"electronics",groups:["electronics"],name:"Unregistered Market",address:"Provider address",distance:2,orderable:false,attributions:[]};
 const cats=[{id:1,name:"Dairy"},{id:2,name:"Grains"}];
 const items=[item,offer];
 const context={
 document:{getElementById:(id)=>id==="db-root"?root:null,querySelectorAll:()=>[]},window:{DEALBASKET_API:"",scrollTo(){}},navigator:{},localStorage:{getItem:()=>null,setItem(){},removeItem(){}},sessionStorage:{getItem:()=>withLocation?JSON.stringify(["User selected area",17.44,78.35]):null,setItem(){}},
 fetch:async(url,opts)=>{history.push(url);const u=new URL(url,"http://localhost");const q=u.searchParams;let data;
 if(u.pathname.endsWith("/health"))data={mode:"real",maps_configured:true,launch_mode:launch};
 else if(u.pathname.endsWith("/location/shops"))data={stores:[other]};
 else if(u.pathname.endsWith("/catalog/savings"))data={store_count:2,compared_count:2,offer_count:1,lowest:items,offers:[offer]};
 else if(u.pathname.endsWith("/catalog/sections"))data=cats.map(c=>({...c,total:1,items:items.filter(p=>p.category_id===c.id)}));
 else if(u.pathname.endsWith("/launch/status"))data={covered:false,ready_stores:0};
 else if(u.pathname.endsWith("/stores")){if(broken)return {ok:false,status:503,json:async()=>({detail:"Catalog offline"})};data=launch?[]:[store];}
 else if(u.pathname.endsWith("/products"))data=(launch?[]:items).filter(x=>(!q.get("q")||x.name.toLowerCase().includes(q.get("q").toLowerCase()))&&(!Number(q.get("category"))||x.category_id===Number(q.get("category"))));
 else if(u.pathname.endsWith("/categories"))data=cats;
 else data=[];
 return {ok:true,json:async()=>data}},setInterval(){},setTimeout,clearTimeout,URL,console,crypto:require("crypto").webcrypto
 };
 vm.runInNewContext(source,context);
 await new Promise(r=>setTimeout(r,40));
 assert(root.innerHTML.includes('id="global-search"'));assert(!/id="global-search"[^>]*disabled/.test(root.innerHTML));
 if(!withLocation){assert(root.innerHTML.includes("Shop nearby, delivered to your door"));assert(!history.some(x=>x.includes("/location/shops")));return}
 if(launch){assert(root.innerHTML.includes("Find shops near you"));assert(root.innerHTML.includes("Unregistered Market"));assert(root.innerHTML.includes("Ordering unavailable"));assert(!root.innerHTML.includes("Shop products"));assert(!root.innerHTML.includes("Partner brand"));assert(root.innerHTML.includes(broken?"Partner catalog unavailable":"Ordering is not active"));return}
 assert(root.innerHTML.includes("Partner Market"));assert(root.innerHTML.includes("Unregistered Market"));assert(root.innerHTML.includes("Ordering unavailable"));assert(root.innerHTML.includes("Partner brand"));
 assert(root.innerHTML.includes("Lowest compared prices"));assert(root.innerHTML.includes("Active supermarket offers"));
 await handlers.click({target:{closest:()=>({dataset:{action:"savings-view",mode:"lowest"}})}});
 assert(history.some(x=>x.includes("scope=supermarkets")&&x.includes("lowest_only=true")));
 await handlers.click({target:{closest:()=>({dataset:{action:"savings-view",mode:"offers"}})}});
 assert(history.some(x=>x.includes("scope=supermarkets")&&x.includes("price_filter=offers")&&x.includes("sort_by=discount")));
 await handlers.click({target:{closest:()=>({dataset:{action:"page",page:"home"}})}});
 assert(root.innerHTML.includes("Browse departments"));assert(root.innerHTML.includes('class="product-shelf"'));assert(root.innerHTML.includes("20% OFF"));assert(!root.innerHTML.includes(">0% OFF"));
 handlers.input({target:{id:"global-search",value:"Milk"}});
 await new Promise(r=>setTimeout(r,300));
 assert(root.innerHTML.includes("Results for “Milk”"));assert(root.innerHTML.includes("₹65.00"));assert(!root.innerHTML.includes("₹80.00"));
 assert(history.some(x=>x.includes("/products?")&&x.includes("q=Milk")));
 await handlers.click({target:{closest:()=>({dataset:{action:"page",page:"home"}})}});
 await handlers.click({target:{closest:()=>({dataset:{action:"category-select",id:"2"}})}});
 assert(root.innerHTML.includes("₹80.00"));assert(!root.innerHTML.includes("₹65.00"));
 await handlers.click({target:{closest:()=>({dataset:{action:"page",page:"home"}})}});
 await handlers.click({target:{closest:()=>({dataset:{action:"store",id:"p1"}})}});
 assert(root.innerHTML.includes("₹65.00"));assert(history.some(x=>x.includes("/catalog/sections")&&x.includes("store_id=p1")));
 await handlers.click({target:{closest:()=>({dataset:{action:"page",page:"directory"}})}});
 assert(root.innerHTML.includes("Explore nearby shops"));
 await handlers.click({target:{closest:()=>({dataset:{action:"shop-group",id:"electronics"}})}});
 assert(root.innerHTML.includes("Unregistered Market"));assert(!root.innerHTML.includes("Partner Market"));
 handlers.input({target:{id:"shop-name-search",value:"unregistered"}});
 assert(root.innerHTML.includes("Unregistered Market"));
 handlers.input({target:{id:"shop-name-search",value:"missing"}});
 assert(root.innerHTML.includes("No shops match"));
 await handlers.click({target:{closest:()=>({dataset:{action:"shop-group",id:"all"}})}});
 await handlers.click({target:{closest:()=>({dataset:{action:"open-shop",id:"p1"}})}});
 assert(root.innerHTML.includes("All available products"));assert(root.innerHTML.includes("₹65.00"));
}
(async()=>{await run(false);await run(true);await run(true,true);await run(true,true,true);console.log("Frontend mocked checks passed: searchable header, location gating, categorized shelves, search query, category view all, store filtering and regular/discount pricing.")})().catch(e=>{console.error(e);process.exit(1)});
