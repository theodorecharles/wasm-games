// Portal 2 uses an independent gravity vector on selected bodies.
IVP_Controller *CPhysicsEnvironment::AlternateController() const
{
    return m_alternateController;
}

void CPhysicsEnvironment::SetAlternateGravity(const Vector &gravity)
{
    m_alternateGravity = gravity;
    IVP_U_Point value;
    ConvertPositionToIVP(gravity, value);
    m_alternateController->set_standard_gravity(&value);
}

float CPhysicsEnvironment::GetDeltaFrameTime(int maxTicks) const
{
    if (maxTicks <= 0) return 0.f;
    // Time until the next step plus the remaining complete steps.
    float remaining = GetNextFrameTime() - GetSimulationTime();
    return MAX(0.f, remaining) + (maxTicks - 1) * GetSimulationTimestep();
}

void CPhysicsEnvironment::ForceObjectsToSleep(IPhysicsObject **objects, int count)
{
    if (!objects) return;
    for (int i = 0; i < count; ++i)
        if (objects[i] && !objects[i]->IsStatic()) objects[i]->Sleep();
}

void CPhysicsEnvironment::DestroyCollideOnDeadObjectFlush(CPhysCollide *model)
{
    if (model && m_retiredShapes.Find(model) < 0) m_retiredShapes.AddToTail(model);
}

void CPhysicsEnvironment::FlushShapes()
{
    extern IPhysicsCollision *physcollision;
    for (int i = m_retiredShapes.Count() - 1; i >= 0; --i) {
        CPhysCollide *shape = m_retiredShapes[i];
        if (!IsCollisionModelUsed(shape)) {
            m_retiredShapes.FastRemove(i);
            physcollision->DestroyCollide(shape);
        }
    }
}

// The client asks for the body state at the end of a previous command.
// Keep IVP's internal clock monotonic and replay only the requested poses.
struct PredictionFrame {
    struct State {
        IPhysicsObject *body;
        Vector position, velocity;
        QAngle angles;
        AngularImpulse spin;
        bool sleeping;
    };
    int command;
    CUtlVector<State> states;
};

void CPhysicsEnvironment::SetPredicted(bool enabled)
{
    if (!enabled) {
        m_history.PurgeAndDeleteElements();
        m_command = -1;
    }
    m_predicted = enabled;
}

void CPhysicsEnvironment::RecordPrediction()
{
    PredictionFrame *frame = nullptr;
    for (int i = m_history.Count() - 1; i >= 0; --i) {
        if (m_history[i]->command == m_command) {
            frame = m_history[i];
            m_history.Remove(i);
            break;
        }
    }
    // MULTIPLAYER_BACKUP in the Portal 2 client.
    if (!frame && m_history.Count() >= 150) {
        frame = m_history[0];
        m_history.Remove(0);
    }
    if (!frame) frame = new PredictionFrame;
    frame->command = m_command;
    frame->states.RemoveAll();
    for (int i = 0; i < m_objects.Count(); ++i) {
        IPhysicsObject *body = m_objects[i];
        if (body->IsStatic()) continue;
        PredictionFrame::State &s = frame->states[frame->states.AddToTail()];
        s.body = body;
        body->GetPosition(&s.position, &s.angles);
        body->GetVelocity(&s.velocity, &s.spin);
        s.sleeping = body->IsAsleep();
    }
    m_history.AddToTail(frame);
}

void CPhysicsEnvironment::ForgetObject(IPhysicsObject *body)
{
    // Both destruction and transfer can reuse the address in the same tick.
    for (int i = 0; i < m_history.Count(); ++i) {
        auto &states = m_history[i]->states;
        for (int j = 0; j < states.Count(); ++j) {
            if (states[j].body != body) continue;
            states.FastRemove(j);
            break;
        }
    }
}

void CPhysicsEnvironment::CorrectHistory(IPhysicsObject *body, const Vector *position, const Vector *velocity)
{
    for (int i = 0; i < m_history.Count(); ++i) {
        auto &states = m_history[i]->states;
        for (int j = 0; j < states.Count(); ++j) {
            auto &s = states[j];
            if (s.body != body) continue;
            if (position) s.position += *position;
            if (velocity) s.velocity += *velocity;
            break;
        }
    }
}

void CPhysicsEnvironment::DoneReferencingPreviousCommands(int command)
{
    for (int i = m_history.Count() - 1; i >= 0; --i) {
        if (m_history[i]->command >= command) continue;
        delete m_history[i];
        m_history.Remove(i);
    }
}

void CPhysicsEnvironment::RestorePredictedSimulation()
{
    for (int i = m_history.Count() - 1; i >= 0; --i) {
        PredictionFrame *frame = m_history[i];
        if (frame->command != m_command) continue;
        for (int j = 0; j < frame->states.Count(); ++j) {
            const auto &s = frame->states[j];
            s.body->SetPosition(s.position, s.angles, true);
            s.body->SetVelocityInstantaneous(&s.velocity, &s.spin);
            if (s.sleeping) s.body->Sleep();
            else s.body->Wake();
        }
        return;
    }
}
