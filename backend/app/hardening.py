"""Distributed fixed-window rate limiting and low-cardinality request metrics."""
import hashlib, json, os, time, threading, secrets
from collections import defaultdict
from fastapi import HTTPException
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool
from functools import lru_cache
PRODUCTION=os.getenv("DEALBASKET_ENV")=="production"
@lru_cache
def redis_client():
    url=os.getenv("DEALBASKET_REDIS_URL")
    if not url:return None
    import redis
    return redis.Redis.from_url(url,socket_timeout=2,socket_connect_timeout=2)
def redis_ready():
    try:
        c=redis_client()
        if c:return bool(c.ping())
        if PRODUCTION:raise RuntimeError("Redis required.")
        return False
    except Exception:
        raise HTTPException(503,"Rate-limit service unavailable.")
def public_candidate_guard():
    """Production code stays gated; public candidate is browse/support only."""
    if os.getenv("DEALBASKET_ENV")!="production":return
    if (os.getenv("DEALBASKET_V20_PUBLIC_CANDIDATE")!="1" or
        os.getenv("DEALBASKET_RELEASE_APPROVED")!="1" or
        os.getenv("DEALBASKET_V17_PAUSE_ORDERS")!="1" or
        os.getenv("DEALBASKET_LIVE_ONLY")!="1"):
        raise RuntimeError("V20 public candidate requires operator approval, real-only launch and paused ordering.")

def enterprise_guard(secret,launch,postgres):
    if PRODUCTION:
        public_candidate_guard()
        if os.getenv("DEALBASKET_RELEASE_APPROVED")!="1":raise RuntimeError("Public deployment requires explicit operator approval after readiness checks.")
        if not launch or not postgres or not os.getenv("DEALBASKET_REDIS_URL") or not os.getenv("DEALBASKET_SECRET") or len(secret)<48:
            raise RuntimeError("Production requires real-only launch, PostgreSQL, Redis, and a strong explicit signing secret.")
        if not os.getenv("DEALBASKET_ORIGINS") or "*" in os.getenv("DEALBASKET_ORIGINS",""):raise RuntimeError("Set explicit production origins.")
local={}; lock=threading.Lock()
def rate_limit(scope,key,limit,seconds,units=1):
    # All workers share an atomic Redis counter. No raw email/IP is stored in Redis.
    stamp=int(time.time())//seconds
    ident="db13:quota:"+scope+":"+hashlib.sha256(json.dumps(key,sort_keys=True).encode()).hexdigest()+":"+str(stamp)
    try:
        c=redis_client()
        if c:
            count=c.eval("local n=redis.call('INCRBY',KEYS[1],ARGV[1]); if n==tonumber(ARGV[1]) then redis.call('EXPIRE',KEYS[1],ARGV[2]) end; return n",1,ident,units,seconds+1)
        else:
            if PRODUCTION:raise RuntimeError("Redis required")
            with lock:
                if len(local)>10000:
                    for k,v in list(local.items()):
                        if v[1]<time.time():local.pop(k,None)
                    if len(local)>10000:raise HTTPException(429,"Local rate limit storage full.")
                count=local.get(ident,(0,0))[0]+units
                local[ident]=(count,time.time()+seconds)
    except HTTPException:raise
    except Exception:raise HTTPException(503,"Rate-limit service unavailable.")
    if count>limit:raise HTTPException(429,"Too many requests. Please wait and retry.",headers={"Retry-After":str(seconds)})
counts=defaultdict(int)
async def middleware(request,call_next):
    start=time.monotonic()
    try:
        if request.url.path.startswith("/api/") and request.url.path not in ("/api/health","/api/ready"):
            await run_in_threadpool(rate_limit,"api",request.client.host if request.client else "local",600,60)
        response=await call_next(request)
    except HTTPException as exc:
        from fastapi.responses import JSONResponse
        response=JSONResponse({"detail":exc.detail},status_code=exc.status_code,headers=exc.headers)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=(self)"
    if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
    if PRODUCTION:
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; connect-src 'self' wss:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
    response.headers["X-Request-ID"]=secrets.token_hex(12)
    with lock:
        counts[(request.method,str(response.status_code//100)+"xx")]+=1
    return response
def metrics_response():
    with lock:
        lines=['# TYPE dealbasket_http_requests_total counter']+[f'dealbasket_http_requests_total{{method="{m}",status_class="{s}"}} {n}' for (m,s),n in sorted(counts.items())]
    return PlainTextResponse("\n".join(lines)+"\n")
