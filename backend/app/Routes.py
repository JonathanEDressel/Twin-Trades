from fastapi import FastAPI
from app.controllers import (
    AuthController, UserController, AdminController,
    PortfolioController, RebalanceController, SubscriptionController,
    BrokerageController, TradeController, WebhookController,
    AdminCongressController, AdminSec13fController, AdminSettingsController, CongressController,
    AdminOpsController, TickerController, LegalController,
)


def register_routes(app: FastAPI) -> None:
    app.include_router(AuthController.router)
    app.include_router(UserController.router)
    app.include_router(AdminController.router)
    app.include_router(PortfolioController.router)
    app.include_router(RebalanceController.router)
    app.include_router(SubscriptionController.router)
    app.include_router(BrokerageController.router)
    app.include_router(TradeController.router)
    app.include_router(WebhookController.router)
    app.include_router(AdminCongressController.router)
    app.include_router(CongressController.router)
    app.include_router(TickerController.router)
    app.include_router(AdminSec13fController.router)
    app.include_router(AdminSettingsController.router)
    app.include_router(AdminOpsController.router)
    app.include_router(LegalController.router)
