// Additional IPhysicsObject methods for the supplied game's VPhysics ABI.
void CPhysicsObject::SetSphereRadius(float radius)
{
    if (m_collideType != COLLIDE_BALL || !IsFinite(radius) || radius <= 0.f ||
        GetSphereRadius() == radius) return;
    const bool enabled = IsCollisionEnabled();
    if (enabled) EnableCollisions(false);
    m_pObject->set_extra_radius(ConvertDistanceToIVP(radius));
    SetVolume((4.f / 3.f) * M_PI * radius * radius * radius);
    if (enabled) EnableCollisions(true);
    if (!IsStatic()) Wake();
}

void CPhysicsObject::SetUseAlternateGravity(bool on)
{
    if (m_alternateGravity == on || IsStatic()) return;
    bool active = IsGravityEnabled();
    if (active) EnableGravity(false);
    m_alternateGravity = on;
    if (active) {
        EnableGravity(true);
        Wake();
    }
}

void CPhysicsObject::SyncWith(IPhysicsObject *other)
{
    if (!other || other == this) return;
    // The caller transforms velocity and pose across the portal and handles
    // held-object mass, damping and inertia overrides separately.
    CPhysicsObject *src = static_cast<CPhysicsObject *>(other);
    SetCollisionHints(src->GetCollisionHints());
    if (m_collideType == COLLIDE_BALL) SetSphereRadius(src->GetSphereRadius());
    if (m_volume != src->m_volume) SetVolume(src->m_volume);
    SetBuoyancyRatio(src->GetBuoyancyRatio());
    if (IsStatic()) return;
    SetUseAlternateGravity(src->m_alternateGravity);
    EnableGravity(src->IsGravityEnabled());
    if (m_dragCoefficient != src->m_dragCoefficient || m_angDragCoefficient != src->m_angDragCoefficient)
        SetDragCoefficient(&src->m_dragCoefficient, &src->m_angDragCoefficient);
    EnableDrag(src->IsDragEnabled());
}

IPredictedPhysicsObject *CPhysicsObject::GetPredictedInterface() const
{
    return !IsStatic() && GetVPhysicsEnvironment()->HasPrediction()
        ? const_cast<CPhysicsObject *>(this) : nullptr;
}

void CPhysicsObject::SetErrorDelta_Position(const Vector &delta)
{
    if (delta.IsValid()) GetVPhysicsEnvironment()->CorrectHistory(this, &delta, nullptr);
}

void CPhysicsObject::SetErrorDelta_Velocity(const Vector &delta)
{
    if (delta.IsValid()) GetVPhysicsEnvironment()->CorrectHistory(this, nullptr, &delta);
}
