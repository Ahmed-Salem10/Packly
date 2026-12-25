"""The design document, checked strictly: only what the editor can draw.

Positions are fractions of the side (0 to 1, with room to hang over an edge)
and sizes are fractions of the side's shorter edge, so a design keeps its look
when the packaging size changes. Everything added after the first release is
optional and may be null, so older designs stay valid as they are. An image names a private file by id; reading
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
    "custom_dieline",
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
    "custom_dieline": frozenset({"sheet"}),
}
MAX_LAYERS = 200
# All outlines of one design together; a request is limited to 1 MiB anyway.
MAX_OUTLINE = 600_000

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,30}$")]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Position = Annotated[float, Field(ge=-1, le=2, allow_inf_nan=False)]
Extent = Annotated[float, Field(gt=0, le=6, allow_inf_nan=False)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


LayerId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
# Absolute moves, lines, curves and closes only: nothing a browser would run.
Outline = Annotated[
    str, StringConstraints(pattern=r"^M[MLCQZ0-9 .,\-]*$", max_length=60_000)
]
LayerFinish = Literal[
    "foil_gold", "foil_silver", "foil_copper", "emboss", "deboss", "spot_uv"
]


class Stop(_Strict):
    at: Unit
    color: Color


class Gradient(_Strict):
    kind: Literal["linear", "radial"]
    angle: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 0
    stops: Annotated[list[Stop], Field(min_length=2, max_length=5)]


class Stroke(_Strict):
    color: Color
    width: Annotated[float, Field(gt=0, le=0.3, allow_inf_nan=False)]
    dashed: bool | None = None


class Crop(_Strict):
    x: Unit
    y: Unit
    w: Annotated[float, Field(ge=0.02, le=1, allow_inf_nan=False)]
    h: Annotated[float, Field(ge=0.02, le=1, allow_inf_nan=False)]

    @model_validator(mode="after")
    def _inside(self) -> "Crop":
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("the crop leaves the picture")
        return self


class _Layer(_Strict):
    id: LayerId
    x: Position
    y: Position
    rotation: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 0
    opacity: Annotated[float, Field(ge=0.05, le=1, allow_inf_nan=False)] = 1
    name: Annotated[str, StringConstraints(max_length=60)] | None = None
    locked: bool | None = None
    hidden: bool | None = None
    group: LayerId | None = None
    flip_x: bool | None = None
    flip_y: bool | None = None
    finish: LayerFinish | None = None


class TextLayer(_Layer):
    type: Literal["text"]
    text: Annotated[str, StringConstraints(max_length=300)]
    font: Code
    size: Extent
    color: Color
    bold: bool = False
    align: Literal["start", "center", "end"] = "center"
    spacing: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0
    # Lines wrap inside this width; without it only typed breaks do.
    width: Extent | None = None
    line_height: Annotated[float, Field(ge=0.8, le=3, allow_inf_nan=False)] | None = (
        None
    )
    direction: Literal["rtl", "ltr"] | None = None
    gradient: Gradient | None = None
    stroke: Stroke | None = None


class ImageLayer(_Layer):
    type: Literal["image"]
    file_id: uuid.UUID
    w: Extent
    h: Extent
    crop: Crop | None = None
    radius: Annotated[float, Field(ge=0, le=0.5, allow_inf_nan=False)] | None = None
    # The PDF this picture was made from, which goes to the factory as well.
    source_file_id: uuid.UUID | None = None
    source_page: Annotated[int, Field(ge=1, le=999)] | None = None


class ShapeLayer(_Layer):
    type: Literal["shape"]
    shape: Code
    color: Color
    w: Extent
    h: Extent
    gradient: Gradient | None = None
    stroke: Stroke | None = None


class PathLayer(_Layer):
    """A free outline in a 100 by 100 box, stretched to the layer."""

    type: Literal["path"]
    d: Outline
    rule: Literal["nonzero", "evenodd"] = "nonzero"
    color: Color | None
    w: Extent
    h: Extent
    gradient: Gradient | None = None
    stroke: Stroke | None = None


Layer = Annotated[
    TextLayer | ImageLayer | ShapeLayer | PathLayer, Field(discriminator="type")
]


class Pattern(_Strict):
    kind: Code
    color: Color
    scale: Annotated[float, Field(ge=0.02, le=1, allow_inf_nan=False)]


class SideArt(_Strict):
    background: Color | None = None
    gradient: Gradient | None = None
    pattern: Pattern | None = None
    layers: Annotated[list[Layer], Field(max_length=MAX_LAYERS)] = []


Millimetres = Annotated[int, Field(ge=10, le=2000)]


class Size(_Strict):
    length_mm: Millimetres
    width_mm: Millimetres
    height_mm: Millimetres


class PrintArea(_Strict):
    """Margins the buyer was given. Packly supplies no values of its own."""

    bleed_mm: Annotated[float, Field(ge=0, le=30, allow_inf_nan=False)]
    safe_mm: Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)]
    # Whether the numbers came from the factory that will print.
    from_factory: bool


class Dieline(_Strict):
    """The factory's own cutting drawing, in millimetres from its corner."""

    name: Annotated[str, StringConstraints(max_length=150)]
    cut: Annotated[
        str, StringConstraints(pattern=r"^(M[MLCQZ0-9 .,\-]*)?$", max_length=200_000)
    ]
    crease: Annotated[
        str, StringConstraints(pattern=r"^(M[MLCQZ0-9 .,\-]*)?$", max_length=200_000)
    ]

    @model_validator(mode="after")
    def _something(self) -> "Dieline":
        if not self.cut and not self.crease:
            raise ValueError("the dieline has no lines")
        return self


class DesignDocument(_Strict):
    product: Product
    size: Size
    material: Literal["kraft", "white"]
    sides: dict[Side, SideArt]
    structure: Code | None = None
    print: PrintArea | None = None
    coating: Literal["matte", "gloss", "soft_touch"] | None = None
    finish_notes: Annotated[str, StringConstraints(max_length=500)] | None = None
    dieline: Dieline | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "DesignDocument":
        if not set(self.sides) <= SIDES[self.product]:
            raise ValueError("a side does not belong to this product")
        if (self.product == "custom_dieline") != (self.dieline is not None):
            raise ValueError("only a custom dieline design has a dieline")
        outlines = sum(
            len(layer.d)
            for art in self.sides.values()
            for layer in art.layers
            if isinstance(layer, PathLayer)
        )
        if outlines > MAX_OUTLINE:
            raise ValueError("the drawing is too detailed")
        return self


DesignKind = Literal["design", "template"]
VersionKind = Literal["auto", "manual", "submitted"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


class DesignWrite(_Strict):
    name: Name
    document: DesignDocument


class DesignCreate(DesignWrite):
    kind: DesignKind = "design"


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


class VersionCreate(_Strict):
    """Freeze the saved design. ``version`` proves which save is meant."""

    version: Annotated[int, Field(ge=1)]
    kind: Literal["manual", "submitted"] = "manual"
    label: Label | None = None


class VersionSummary(BaseModel):
    id: uuid.UUID
    design_id: uuid.UUID | None
    number: int
    kind: VersionKind
    name: str
    label: str | None
    sha256: str
    created_at: datetime


class VersionRead(VersionSummary):
    document: DesignDocument


class VersionList(BaseModel):
    items: list[VersionSummary]


class VersionRestore(_Strict):
    version: Annotated[int, Field(ge=1)]
    version_id: uuid.UUID


class DesignStats(BaseModel):
    """The organization's own use of the tool, counted from its saved rows."""

    designs: int
    templates: int
    edited_last_30_days: int
    sent: int
    rfqs_with_design: int
    offers_on_designs: int
    products: dict[str, int]


class BrandColor(_Strict):
    name: Annotated[str, StringConstraints(max_length=40)]
    color: Color


class BrandLogo(_Strict):
    name: Annotated[str, StringConstraints(max_length=100)]
    file_id: uuid.UUID


class BrandKitContent(_Strict):
    colors: Annotated[list[BrandColor], Field(max_length=24)] = []
    heading_font: Code | None = None
    body_font: Code | None = None
    logos: Annotated[list[BrandLogo], Field(max_length=12)] = []


class BrandKitWrite(_Strict):
    # 0 the first time.
    version: Annotated[int, Field(ge=0)]
    kit: BrandKitContent


class BrandKitRead(BaseModel):
    version: int
    kit: BrandKitContent
