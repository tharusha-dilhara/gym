"""
API Gateway - Port 8080
Routes all incoming requests to the appropriate downstream microservice
using httpx as a reverse proxy. Provides a unified entry point with
Swagger documentation listing all available routes.
"""

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
import httpx

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Gym Management API Gateway",
    description=(
        "Unified API Gateway that proxies requests to the underlying microservices:\n\n"
        "| Prefix           | Service           | Port |\n"
        "|------------------|-------------------|------|\n"
        "| `/api/member`    | Member Service    | 8081 |\n"
        "| `/api/trainer`   | Trainer Service   | 8082 |\n"
        "| `/api/class`     | Class Service     | 8083 |\n"
        "| `/api/equipment` | Equipment Service | 8084 |\n"
        "| `/api/attendance`| Attendance Service| 8085 |\n"
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ─── Service Registry ─────────────────────────────────────────────────────────

SERVICE_MAP = {
    "member":     "http://localhost:8081",
    "trainer":    "http://localhost:8082",
    "class":      "http://localhost:8083",
    "equipment":  "http://localhost:8084",
    "attendance": "http://localhost:8085",
}

# Shared async client with reasonable timeouts
http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))

# ─── Proxy Helper ─────────────────────────────────────────────────────────────

async def _proxy(request: Request, service_name: str, downstream_path: str) -> JSONResponse:
    base_url = SERVICE_MAP.get(service_name)
    if base_url is None:
        raise HTTPException(status_code=404, detail=f"Unknown service: '{service_name}'")

    target_url = f"{base_url}{downstream_path}"
    if request.url.query:
        target_url += f"?{request.url.query}"

    # Forward body for mutating methods
    body = await request.body()

    # Forward relevant headers (strip host to avoid conflicts)
    forward_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length")
    }

    try:
        upstream_response = await http_client.request(
            method=request.method,
            url=target_url,
            headers=forward_headers,
            content=body,
        )
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail=f"Service '{service_name}' at {base_url} is not reachable. "
                   "Ensure the service is running.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail=f"Service '{service_name}' timed out.",
        )

    # Propagate the downstream response as-is
    try:
        json_body = upstream_response.json()
    except Exception:
        json_body = {"raw": upstream_response.text}

    return JSONResponse(
        content=json_body,
        status_code=upstream_response.status_code,
        headers={
            k: v for k, v in upstream_response.headers.items()
            if k.lower() not in ("content-length", "transfer-encoding")
        },
    )


# ─── Gateway Routes ───────────────────────────────────────────────────────────

@app.get("/", tags=["Gateway"])
async def gateway_health():
    return {
        "service": "API Gateway",
        "status": "running",
        "port": 8080,
        "routes": {f"/api/{k}": v for k, v in SERVICE_MAP.items()},
    }


@app.api_route(
    "/api/member/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    tags=["Member Routes"],
    summary="Proxy → Member Service (8081)",
)
async def member_proxy(path: str, request: Request):
    return await _proxy(request, "member", f"/members/{path}")


@app.api_route(
    "/api/member",
    methods=["GET", "POST"],
    tags=["Member Routes"],
    summary="Proxy → Member Service (8081) – collection",
)
async def member_proxy_root(request: Request):
    return await _proxy(request, "member", "/members")


@app.api_route(
    "/api/trainer/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    tags=["Trainer Routes"],
    summary="Proxy → Trainer Service (8082)",
)
async def trainer_proxy(path: str, request: Request):
    return await _proxy(request, "trainer", f"/trainers/{path}")


@app.api_route(
    "/api/trainer",
    methods=["GET", "POST"],
    tags=["Trainer Routes"],
    summary="Proxy → Trainer Service (8082) – collection",
)
async def trainer_proxy_root(request: Request):
    return await _proxy(request, "trainer", "/trainers")


@app.api_route(
    "/api/class/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    tags=["Class Routes"],
    summary="Proxy → Class Service (8083)",
)
async def class_proxy(path: str, request: Request):
    return await _proxy(request, "class", f"/classes/{path}")


@app.api_route(
    "/api/class",
    methods=["GET", "POST"],
    tags=["Class Routes"],
    summary="Proxy → Class Service (8083) – collection",
)
async def class_proxy_root(request: Request):
    return await _proxy(request, "class", "/classes")


@app.api_route(
    "/api/equipment/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    tags=["Equipment Routes"],
    summary="Proxy → Equipment Service (8084)",
)
async def equipment_proxy(path: str, request: Request):
    return await _proxy(request, "equipment", f"/equipment/{path}")


@app.api_route(
    "/api/equipment",
    methods=["GET", "POST"],
    tags=["Equipment Routes"],
    summary="Proxy → Equipment Service (8084) – collection",
)
async def equipment_proxy_root(request: Request):
    return await _proxy(request, "equipment", "/equipment")


@app.api_route(
    "/api/attendance/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    tags=["Attendance Routes"],
    summary="Proxy → Attendance Service (8085)",
)
async def attendance_proxy(path: str, request: Request):
    return await _proxy(request, "attendance", f"/attendance/{path}")


@app.api_route(
    "/api/attendance",
    methods=["GET", "POST"],
    tags=["Attendance Routes"],
    summary="Proxy → Attendance Service (8085) – collection",
)
async def attendance_proxy_root(request: Request):
    return await _proxy(request, "attendance", "/attendance")


# ─── Shutdown ─────────────────────────────────────────────────────────────────

@app.on_event("shutdown")
async def shutdown_event():
    await http_client.aclose()
