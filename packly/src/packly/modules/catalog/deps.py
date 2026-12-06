from typing import Annotated

from fastapi import Depends

from packly.modules.identity.deps import StaffAccess, StaffContext
from packly.modules.identity.models import MembershipType

# Layer 2 (design 5.3): staff membership read from the database on every
# request. Graded since Step 2.7 (plan 4.1): every staff role reads the
# catalog; writing it needs staff member or owner (a staff viewer gets 403).
StaffReader = Annotated[StaffContext, Depends(StaffAccess(MembershipType.viewer))]
StaffWriter = Annotated[StaffContext, Depends(StaffAccess(MembershipType.member))]
