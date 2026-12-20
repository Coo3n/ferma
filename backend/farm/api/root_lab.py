"""Root Lab REST endpoints. Polling only reads the durable journal."""
import threading
from concurrent.futures import TimeoutError
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, model_validator

from ..devices import registry
from ..root_lab import identity
from ..root_lab.models import LabError, RootRequest, initial
from ..root_lab.providers import CapabilityProviderRegistry
from ..root_lab.service import Service

router = APIRouter(prefix="/api/devices/{serial}/root")
_lock = threading.Lock()
_service = None


def get_service():
    global _service
    with _lock:
        if _service is None:
            try:
                _service = Service(registry)
            except LabError:
                raise
            except Exception:
                raise LabError("audit_storage_unavailable", 503) from None
        return _service


def stop():
    global _service
    with _lock:
        if _service:
            _service.close()
            _service = None


class Status(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: Optional[UUID] = None
    request_id: Optional[UUID] = None

    @model_validator(mode="after")
    def single_key(self):
        if self.job_id and self.request_id:
            raise ValueError("one status key expected")
        return self


def failure(exc, serial, service=None):
    result = initial(serial)
    result.update(state="error", device_state="error", reason_code=exc.code, detail=exc.code)
    if exc.code == "quarantine_active":
        result.update(quarantine=True, device_state="quarantined")
    if service:
        service.decorate(result)
    else:
        CapabilityProviderRegistry().decorate(result, blocked=exc.code)
    return JSONResponse(result, status_code=exc.status)


@router.post("/status")
def status(serial: str, body: Optional[Status] = None):
    try:
        return get_service().status(serial, str(body.job_id) if body and body.job_id else None,
                                    str(body.request_id) if body and body.request_id else None)
    except LabError as exc:
        return failure(exc, serial)


class ProviderSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Optional[str] = None
    packages: Optional[list[str]] = None
    verify: Optional[str] = None
    image: Optional[str] = None
    original_image: Optional[str] = None
    product: Optional[str] = None
    allow_flash: bool = False

    @model_validator(mode="after")
    def known_fields(self):
        if self.verify is not None and self.verify not in ("reconnect", "reboot"):
            raise ValueError("verify must be reconnect or reboot")
        return self


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acquisition: Optional[ProviderSelection] = None
    hiding: Optional[ProviderSelection] = None


def registry_report(service, serial):
    cfg = service.provider_config(serial)
    current = service.status(serial)
    summary = current.get("identity_summary")
    selected = {key: current["capability"][key] for key in ("auto_root", "masking")}
    kinds = {}
    for kind, table in (("acquisition", service.root_registry.acquisition),
                        ("hiding", service.root_registry.hiding)):
        rows = []
        for name, adapter in table.items():
            params = cfg.get(kind, {}) if cfg.get(kind, {}).get("provider") == name else {}
            cap = adapter.capability(params, summary)
            rows.append(dict(name=name, configured=cfg.get(kind, {}).get("provider") == name,
                             status=cap["status"], available=cap["available"],
                             reason_code=cap.get("reason_code"), scope=cap.get("scope")))
        kinds[kind] = rows
    return dict(serial=serial, config=cfg, **kinds,
                status=selected,
                feature_flags={"adb_root": service.enable_root,
                               "avd": identity.is_avd(serial)},
                mask_status="provider_absent" if selected["masking"]["status"] == "provider_absent"
                else "unverified_provider_configured")


@router.get("/providers")
def providers(serial: str):
    try:
        return registry_report(get_service(), serial)
    except LabError as exc:
        return failure(exc, serial)


@router.put("/providers")
def configure(serial: str, body: ProviderConfig):
    try:
        service = get_service()
        kinds = {}
        selection_of = {"acquisition": body.acquisition, "hiding": body.hiding}
        for kind, selection in selection_of.items():
            if kind not in body.model_fields_set:
                continue
            if selection is not None and selection.provider is not None \
                    and not service.root_registry.resolve(kind, selection.provider):
                raise LabError("unknown_provider", 422)
            kinds[kind] = (selection.model_dump(exclude_none=True) or None
                           if selection is not None else None)
        service.store.set_provider_config(serial, **kinds)
        return registry_report(service, serial)
    except LabError as exc:
        return failure(exc, serial)


@router.get("/logs")
def logs(serial: str, after: int = Query(0, ge=0, le=2**63-1)):
    try:
        return get_service().logs(serial, after)
    except LabError as exc:
        return failure(exc, serial)


def endpoint(action):
    def submit(serial: str, body: RootRequest, response: Response):
        service = None
        try:
            service = get_service()
            future = service.submit(serial, action, body)
            try:
                result = future.result(timeout=0.15)
            except TimeoutError:
                result = service.status(serial, future.job_id)
            if not result["terminal"]:
                response.status_code = 202
            elif result["reason_code"]:
                response.status_code = 503 if result["reason_code"] == "audit_storage_unavailable" else 409
                result = dict(result, detail=result["reason_code"])
            return result
        except LabError as exc:
            return failure(exc, serial, service)
    return submit


for _action in ("preview", "verify", "auto-root", "snapshot", "restore", "rollback", "mask", "unmask"):
    router.add_api_route("/" + _action, endpoint(_action), methods=["POST"], name="root_" + _action)


@router.post("/{action}", include_in_schema=False)
def invalid_action(serial: str, action: str):
    return failure(LabError("invalid_action", 422), serial)
