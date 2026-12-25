from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.db.session import check_database_health
from app.modules.auth.router import router as auth_router
from app.modules.blind_discovery.router import router as blind_discovery_router
from app.modules.imports.router import router as imports_router
from app.modules.inventory.router import router as inventory_router
from app.modules.logistics.router import router as logistics_router
from app.modules.notifications.router import router as notifications_router
from app.modules.organizations.router import router as organizations_router
from app.modules.procurement_network.router import router as procurement_network_router
from app.modules.search.router import router as search_router
from app.modules.suppliers.router import router as suppliers_router


def create_app() -> FastAPI:
    """Create and configure the PartSync FastAPI modular monolith."""
    settings = get_settings()

    openapi_tags = [
        {"name": "System", "description": "Service liveness and PostgreSQL/PostGIS health checks."},
        {"name": "Authentication", "description": "User registration, JWT login, and authenticated profile endpoints."},
        {"name": "Organizations", "description": "Organization registration, visibility, updates, and admin verification."},
        {"name": "Inventory", "description": "Organization-isolated manual inventory CRUD and stock verification."},
        {"name": "Inventory Imports", "description": "Spreadsheet upload, column mapping, validation, review, and idempotent stock import."},
        {"name": "Search", "description": "Authenticated hybrid part discovery, exact identifier lookup, explainable ranking, and compatibility comparison."},
        {"name": "Suppliers", "description": "Verified supplier profiles, geospatial nearby search, stock discovery, and explainable supplier ranking."},
        {"name": "Procurement Network", "description": "RFQs, supplier quotations, quote comparisons, purchase orders, and procurement tracking."},
        {"name": "Logistics", "description": "Shipments, dispatch, carrier tracking, partial fulfilment, delivery confirmation, and exceptions."},
        {"name": "Notifications", "description": "Organization-scoped in-app procurement alerts and read-state management."},
        {"name": "Blind Discovery", "description": "Organization-level privacy preferences for Blind Inventory Discovery participation."},
    ]

    application = FastAPI(
        title=settings.APP_NAME,
        version="0.2.0",
        description=(
            "PartSync — Industrial Spare Parts Intelligence Network (Modular Monolith API). "
            "Supports organization registration, JWT authentication, RBAC + cross-organization isolation, "
            "and manual inventory management with stock verification."
        ),
        openapi_tags=openapi_tags,
    )

    @application.exception_handler(AppException)
    def app_exception_handler(_request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["System"])
    @application.get("/api/v1/health", tags=["System"])
    def health_check() -> JSONResponse:
        db_connected, postgis_enabled, error_detail = check_database_health()
        if not db_connected:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "degraded",
                    "database": "disconnected",
                    "postgis": False,
                    "detail": error_detail if settings.DEBUG else "Database unavailable",
                },
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "database": "connected",
                "postgis": postgis_enabled,
            },
        )

    application.include_router(auth_router)
    application.include_router(organizations_router)
    application.include_router(inventory_router)
    application.include_router(imports_router)
    application.include_router(search_router)
    application.include_router(suppliers_router)
    application.include_router(procurement_network_router)
    application.include_router(logistics_router)
    application.include_router(notifications_router)
    application.include_router(blind_discovery_router)

    return application


app = create_app()
