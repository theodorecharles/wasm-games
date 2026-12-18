"""Contact response of joined rigid bodies from the pinned Open1560 assembly."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 body matrix assembly")
    return _SOURCE


_SOURCE = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "mmphysics/inertia.h"
#include "mmphysics/joint3dof.h"

// game.asm 279122-279151.
void CrossProdMatrix(Matrix34* result, const Vector3& arm)
{
    result->m0 = {0, -arm.z, arm.y};
    result->m1 = {arm.z, 0, -arm.x};
    result->m2 = {-arm.y, arm.x, 0};
    result->m3 = {};
}

namespace {
void addRotation(Matrix34& lhs, const Matrix34& rhs)
{
    lhs.m0 += rhs.m0;
    lhs.m1 += rhs.m1;
    lhs.m2 += rhs.m2;
}

Matrix34 jointInverse(const asInertialCS* first, const asInertialCS* second, const Vector3& position)
{
    Matrix34 a, b;
    first->CalcCMatrix(a, position);
    second->CalcCMatrix(b, position);
    addRotation(a, b);
    return a.Inverse();
}

Matrix34 jointResponse(const asInertialCS& body, const Vector3& jointArm, const Vector3& contact)
{
    Matrix34 joint, point;
    CrossProdMatrix(&joint, jointArm);
    CrossProdMatrix(&point, contact - body.Matrix.m3);

    Matrix34 scaled, orientationT, angular, jointT, result;
    scaled.Dot3x3(body.Matrix, point);
    scaled.m0 *= body.InvInertia.x;
    scaled.m1 *= body.InvInertia.y;
    scaled.m2 *= body.InvInertia.z;
    orientationT.Transpose(body.Matrix);
    angular.Dot3x3(orientationT, scaled);
    jointT.Transpose(joint);
    result.Dot3x3(jointT, angular);
    result.m0.x += body.InvMass;
    result.m1.y += body.InvMass;
    result.m2.z += body.InvMass;
    return result;
}

void constrainResponse(Matrix34& result, const Matrix34& inverse, const Matrix34& response)
{
    Matrix34 product, transpose, correction;
    product.Dot3x3(inverse, response);
    transpose.Transpose(response);
    correction.Dot3x3(transpose, product);
    result.m0 -= correction.m0;
    result.m1 -= correction.m1;
    result.m2 -= correction.m2;
    result.m3 = {};
}
}

// game.asm 278106-278378.
void Joint3Dof::GetCMatrix(const asInertialCS* body, Matrix34& result, const Vector3& point)
{
    body->CalcCMatrix(result, point);
    const Matrix34 inverse = jointInverse(ICS1, ICS2, Position);
    const Matrix34 response = jointResponse(*body, Position - body->Matrix.m3, point);
    constrainResponse(result, inverse, response);
}

// game.asm 278381-278859. Both joint-arm subtractions use the first body's
// origin. The contact-arm subtractions use each body's own origin.
void Joint3Dof::GetCMatrix(const asInertialCS* first, const asInertialCS* second, Matrix34& result,
    const Vector3& point)
{
    Matrix34 other;
    first->CalcCMatrix(result, point);
    second->CalcCMatrix(other, point);
    addRotation(result, other);

    const Matrix34 inverse = jointInverse(first, second, Position);
    const Vector3 arm = Position - first->Matrix.m3;
    Matrix34 response = jointResponse(*first, arm, point);
    addRotation(response, jointResponse(*second, arm, point));
    constrainResponse(result, inverse, response);
}
'''
