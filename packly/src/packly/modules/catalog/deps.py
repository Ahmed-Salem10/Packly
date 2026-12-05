from typing import Annotated

from fastapi import Depends

from packly.modules.identity.deps import StaffAccess, StaffContext

# Layer 2 (design 5.3): staff membership read from the database on every
# request. Every staff role passes until Step 2.7 grades the catalog writes.
StaffUser = Annotated[StaffContext, Depends(StaffAccess())]
