"""The design document, checked strictly: only what the editor can draw.

Positions are fractions of the side (0 to 1, with room to hang over an edge)
and sizes are fractions of the side's shorter edge, so a design keeps its look
when the packaging size changes. An image names a private file by id; reading
it goes through the files API, which checks the organization again.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Product = Literal[
    "shipping_box",
    "product_box",
    "pizza_box",
    "paper_bag",
    "paper_cup",
    "food_wrap",
    "pouch",
]
Side = Literal["front", "back", "left", "right", "top", "bottom", "wrap", "sheet"]
_BOX = frozenset({"front", "back", "left", "right", "top", "bottom"})
SIDES: dict[str, frozenset[str]] = {
    "shipping_box": _BOX,
    "product_box": _BOX,
    "pizza_box": _BOX,
    "paper_bag": frozenset({"front", "back", "left", "right"}),
    "paper_cup": frozenset({"wrap"}),
    "food_wrap": frozenset({"sheet"}),
    "pouch": frozenset({"front", "back"}),
}
MAX_LAYERS = 40

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,30}$")]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Position = Annotated[float, Field(ge=-1, le=2, allow_inf_nan=False)]
Extent = Annotated[float, Field(gt=0, le=6, allow_inf_nan=False)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Layer(_Strict):
    id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
    x: Position
    y: Position
    rotation: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 0
    opacity: Annotated[float, Field(ge=0.05, le=1, allow_inf_nan=False)] = 1


class TextLayer(_Layer):
    type: Literal["text"]
    text: Annotated[str, StringConstraints(max_length=300)]
    font: Code
    size: Extent
    color: Color
    bold: bool = False
    align: Literal["start", "center", "end"] = "center"
    spacing: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0


class ImageLayer(_Layer):
    type: Literal["image"]
    file_id: uuid.UUID
    w: Extent
    h: Extent


class ShapeLayer(_Layer):
    type: Literal["shape"]
    shape: Code
    color: Color
    w: Extent
    h: Extent


Layer = Annotated[TextLayer | ImageLayer | ShapeLayer, Field(discriminator="type")]


class Pattern(_Strict):
    kind: Code
    color: Color
    scale: Annotated[float, Field(ge=0.02, le=1, allow_inf_nan=False)]


class SideArt(_Strict):
    background: Color | None = None
    pattern: Pattern | None = None
    layers: Annotated[list[Layer], Field(max_length=MAX_LAYERS)] = []


Millimetres = Annotated[int, Field(ge=10, le=2000)]


class Size(_Strict):
    length_mm: Millimetres
    width_mm: Millimetres
    height_mm: Millimetres


class DesignDocument(_Strict):
    product: Product
    size: Size
    material: Literal["kraft", "white"]
    sides: dict[Side, SideArt]

    @model_validator(mode="after")
    def _known_sides(self) -> "DesignDocument":
        if not set(self.sides) <= SIDES[self.product]:
            raise ValueError("a side does not belong to this product")
        return self


class DesignWrite(_Strict):
    name: Name
    document: DesignDocument


class DesignReplace(DesignWrite):
    version: Annotated[int, Field(ge=1)]


class DesignRead(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    document: DesignDocument
    created_at: datetime
    updated_at: datetime


class DesignPage(BaseModel):
    items: list[DesignRead]
    next_cursor: str | None
