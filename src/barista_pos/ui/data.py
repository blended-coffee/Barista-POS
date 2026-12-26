"""The Data screen: adding and editing records by hand."""

import shutil
import uuid
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QImageReader

from ..core.records import KINDS, MODE_TYPES, RecordError
from ..erpnext.pull import image_path


class DataEditor(QObject):
    rowsChanged = Signal()

    def __init__(self, backend):
        super().__init__(backend)
        self.b = backend
        self.records = backend.records
        self._kind, self._text, self._rows = "items", "", []

    def reload(self) -> None:
        self._rows = [
            {
                "id": str(r["id"]), "name": r["name"], "note": r["note"], "active": bool(r["active"]),
                "price": self.b.money(Decimal(r["rate"])) if r["rate"] else "", "source": {"erpnext": "ERPNext", "local": "Local"}.get(r["source"], ""),
            }
            for r in self.records.rows(self._kind, self._text)
            if self._kind != "modes" or self.b.settings.use_erpnext or r["local"]
        ]
        self.rowsChanged.emit()

    @Property("QVariantList", notify=rowsChanged)
    def rows(self):
        return self._rows

    @Slot(bool, result="QVariantList")
    def kinds(self, hospitality: bool):
        return [
            {"key": k, "label": v["label"], "one": v["one"]}
            for k, v in KINDS.items() if hospitality or not v["hospitality"]
        ]

    @Slot(str, str)
    def show(self, kind: str, text: str) -> None:
        self._kind, self._text = kind, text
        self.reload()

    @Slot(str, result="QVariantList")
    def fields(self, kind: str):
        return KINDS[kind]["fields"]

    @Slot(str, result="QVariantList")
    def choices(self, key: str):
        if key == "type":
            return [{"id": k, "name": name, "note": ""} for k, name in MODE_TYPES.items()]
        kind = {"item_group": "groups", "area_id": "areas"}[key]
        # Items hold their group by name; tables hold their area by id.
        return [
            {"id": r["name"] if kind == "groups" else str(r["id"]), "name": r["name"], "note": ""}
            for r in self.records.names(kind)
        ]

    def _id(self, record_id: str):
        return record_id if self._kind == "items" or not record_id else int(record_id)

    @Slot(str, result="QVariantMap")
    def load(self, record_id: str):
        """Form values for a record, or the starting values of a new one."""
        if not record_id:
            return {f["key"]: f.get("initial", "") for f in KINDS[self._kind]["fields"]}
        try:
            record = self.records.get(self._kind, self._id(record_id))
        except RecordError as e:
            self.b.message.emit("bad", str(e))
            self.reload()
            return {}
        return {k: v if isinstance(v, bool) else "" if v is None else str(v) for k, v in record.items()}

    def _try(self, action) -> str:
        try:
            action()
        except RecordError as e:
            return str(e)
        self.reload()
        self.b.records_changed()
        return ""

    @Slot(str, "QVariantMap", result=str)
    def save(self, record_id: str, values: dict) -> str:
        """Returns what's wrong, or nothing if saved."""
        old = self.b.settings.cashier
        renames_me = False
        if self._kind == "cashiers" and record_id:
            row = self.records.get("cashiers", int(record_id))
            renames_me = row["name"] == old

        def action():
            self.records.save(self._kind, self._id(record_id), values)
            if renames_me:
                self.b.settings.cashier = values["name"].strip()
                self.b.save_settings()

        return self._try(action)

    @Slot(str, bool, result=str)
    def setActive(self, record_id: str, active: bool) -> str:
        return self._try(lambda: self.records.set_active(self._kind, self._id(record_id), active))

    @Slot(str, result=str)
    def remove(self, record_id: str) -> str:
        return self._try(lambda: self.records.delete(self._kind, self._id(record_id)))

    @Slot(QUrl, result=str)
    def addPicture(self, url: QUrl) -> str:
        """Copy a picture into the app's folder. Returns its reference, or nothing if unusable."""
        source = Path(url.toLocalFile())
        if not QImageReader(str(source)).canRead():
            self.b.message.emit("bad", "That file isn't a picture this app can show.")
            return ""
        image = f"local:{uuid.uuid4().hex}"
        self.b.images.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(source, image_path(self.b.images, image))
        except OSError as e:
            self.b.message.emit("bad", f"Couldn't copy the picture: {e.strerror}")
            return ""
        return image
