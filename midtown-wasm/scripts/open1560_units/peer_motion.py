"""Pinned asNetObject base initialization, node update and diagnostic."""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 peer motion source")
    name = "?PositionUpdate@asNetObject@@UAEXPAVMatrix34@@VVector3@@MMM@Z"
    procedure = assembly.split(name + " PROC PUBLIC\n", 1)[1].split(name + " ENDP", 1)[0]
    label = re.search(r"push offset (asc_[0-9A-F]+)\n    call \?Quitf@@", procedure)
    if not label:
        raise ValueError("Unexpected asNetObject position dispatch")
    message = re.search(r"^" + label[1] + r" db '([a-zA-Z0-9(): .-]+)',0$", assembly, re.M)
    if not message:
        raise ValueError("Unexpected asNetObject position diagnostic")
    return _CPP.replace("@DIAGNOSTIC@", message[1])


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 mmnetwork/netobject procedures.
#include "data7/quitf.h"
#include "vector7/matrix34.h"
#include "mmnetwork/netobject.h"

asNetObject::asNetObject() : PlayerID(0), ICS(nullptr) {}

void asNetObject::Update()
{
    asNode::Update();
}

// The separate, message-taking overload is implemented by mmNetObject.
// The original five-argument base virtual deliberately rejects dispatch.
void asNetObject::PositionUpdate(Matrix34*, Vector3, f32, f32, f32)
{
    Quitf("@DIAGNOSTIC@");
}
'''

