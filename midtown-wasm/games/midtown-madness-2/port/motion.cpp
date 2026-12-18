// Independent two-axle dynamics model. The supplied OpenMM2 vehicle sources
// list the original methods but contain no implementation of vehCarSim.
#include <algorithm>
#include <cmath>

namespace {
constexpr double dt = 1.0 / 120.0;
constexpr double gravity = 9.80665;
constexpr double wattsPerHorsepower = 745.699872;
constexpr double rollingResistance = 0.015;
constexpr double airDensity = 1.225;
constexpr double steeringRate = 1.8;
constexpr double steeringReturn = 3.6;
constexpr double launchSpeed = 4.0;
constexpr double reverseSpeed = 6.0;
// A tick is synchronous. Its caller owns each vehicle's complete state.
double output[7];

struct Forces {
    double forward, right;
};

// Forces divided by vehicle mass, in chassis axes. The two tire patches
// represent a whole axle. Saturate the combined force, so locking an axle
// for braking reduces lateral authority instead of doubling available grip.
Forces axle(double forward, double side, double steer, double normal,
            double peak, double slide, double optimum, double request, double brake)
{
    const double s = std::sin(steer), c = std::cos(steer);
    const double along = forward * c + side * s;
    const double slip = (forward * s - side * c) / std::max(3.0, std::abs(along));
    const double ratio = slip / optimum;
    const double saturation = std::clamp(std::abs(ratio) - 1.0, 0.0, 1.0);
    const double available = normal * (peak + (slide - peak) * saturation);
    // Anti-lock service brakes reserve cornering authority on each axle.
    // The handbrake can still lock a wheel and break traction.
    const double limit = available * (1.0 - 0.12 * brake);
    const double drive = std::clamp(request, -limit, limit);
    const double reserve = std::sqrt(std::max(0.0, available * available - drive * drive));
    const double lateral = std::clamp(ratio * available, -reserve, reserve);
    return {drive * c - lateral * s, drive * s + lateral * c};
}
}

// Local forward is -Z, right is +X. Positive yaw and steer turn right.
// x/z describe the rendered origin. Velocity is integrated at the center
// of mass, then the corresponding rigid offset is reapplied to the origin.
extern "C" const double* tick(double x, double z, double yaw, double velocity,
    double wheelAngle, double side, double yawRate, double mass, double horsepower,
    double length, double tail, double cgZ, double cgHeight, double inertia,
    double steeringLimit, double speedSteer, double driveFront, double dragArea,
    double topSpeed, double yawDamping, double yawDamping2,
    double frontGrip, double backGrip, double frontSlide, double backSlide,
    double frontSlip, double backSlip, double brakeCoefficient,
    double frontBrake, double backBrake, double frontHand, double backHand,
    double steering, double throttle, double brake, double handbrake,
    double grade, int reverse)
{
    const double speed = std::abs(velocity);
    const double direction = reverse ? -1.0 : 1.0;
    // With speed-sensitive steering enabled, full input approaches the
    // no-slip turning limit, a = v² tan(angle) / wheelbase.
    const double gripAngle = std::atan2(gravity * std::min(frontGrip, backGrip) * length, speed * speed);
    const double command = steering * std::min(steeringLimit,
        steeringLimit + speedSteer * (gripAngle - steeringLimit));
    // High-speed steering assist: follow the requested turn while correcting
    // axle slip. A held handbrake deliberately reduces counter-steering.
    const double desiredRate = velocity * std::tan(command) / length;
    const double assist = speedSteer * std::clamp((speed - 8.0) / 12.0, 0.0, 1.0)
                          * (1.0 - 0.5 * handbrake);
    const double correction = 0.5 * std::atan2(side, std::max(1.0, speed))
                              + 0.12 * (desiredRate - yawRate);
    const double target = std::clamp(command + assist * correction, -steeringLimit, steeringLimit);
    const bool returning = wheelAngle * target <= 0 || std::abs(target) < std::abs(wheelAngle);
    const double slew = dt * (returning ? steeringReturn : steeringRate);
    wheelAngle += std::clamp(target - wheelAngle, -slew, slew);

    // Infer the driven-axle split and tire curve from the selected tune.
    // Transfer normal load rearward under acceleration and forward when braking.
    const double rear = tail - cgZ;
    const double front = length - rear;
    const double horizontal = std::sqrt(std::max(0.0, 1.0 - grade * grade));
    const double normal = gravity * horizontal;
    const double fullPower = horsepower * wattsPerHorsepower / (mass * std::max(speed, launchSpeed));
    // A soft power cut at the high gear endpoint still permits downhill
    // coasting. Reverse retains the existing low-speed gear limit.
    const double torque = std::clamp((topSpeed - speed) / (0.05 * topSpeed), 0.0, 1.0);
    const double drive = brake || handbrake ? 0 : throttle * fullPower * torque;
    const double service = brake * brakeCoefficient;
    const double request = std::clamp(drive - gravity * (service + handbrake),
                                     -normal * backGrip, normal * frontGrip);
    const double bias = std::clamp((rear - direction * request * cgHeight / gravity) / length, 0.1, 0.9);
    const double frontLoad = normal * bias;
    const double backLoad = normal - frontLoad;
    const double fraction = driveFront < 0 ? bias : driveFront;
    const double brakeShare = frontBrake * bias / (frontBrake * bias + backBrake * (1.0 - bias));
    const double frontRequest = drive * fraction - normal * service * brakeShare - frontLoad * handbrake * frontHand;
    const double backRequest = drive * (1.0 - fraction) - normal * service * (1.0 - brakeShare) - backLoad * handbrake * backHand;
    const Forces f = axle(velocity, side + yawRate * front, wheelAngle, frontLoad,
                          frontGrip, frontSlide, frontSlip, direction * frontRequest, brake);
    const Forces b = axle(velocity, side - yawRate * rear, 0, backLoad,
                          backGrip, backSlide, backSlip, direction * backRequest, brake);

    const double resistance = rollingResistance * normal + 0.5 * airDensity * dragArea * speed * speed / mass;
    const double ax = f.forward + b.forward - direction * resistance - gravity * grade;
    const double ay = f.right + b.right - 0.5 * airDensity * length * cgHeight * side * std::abs(side) / mass;
    const double angular = (front * f.right - rear * b.right) / inertia;
    const double v = velocity + ax * dt;
    const double u = side + ay * dt;
    // Blend to a rolling constraint near rest. This avoids ill-conditioned
    // tire slip at zero speed, including reverse starts and parking turns.
    const double blend = std::clamp((speed - 1.0) / 3.0, 0.0, 1.0);
    const double curvature = std::tan(wheelAngle) / length;
    const double slowRate = velocity * curvature;
    const double dynamicRate = (yawRate + angular * dt) /
        (1.0 + dt * (yawDamping + yawDamping2 * std::abs(yawRate)));
    double rate = slowRate + blend * (dynamicRate - slowRate);
    const double turn = (yawRate + rate) * 0.5 * dt;
    const double cosTurn = std::cos(turn), sinTurn = std::sin(turn);
    const double projected = std::max(0.0, direction * (v * cosTurn + u * sinTurn));
    const double next = projected == 0 ? 0 : direction * (reverse ? std::min(reverseSpeed, projected) : projected);
    const double slowSide = rear * next * curvature;
    double lateral = slowSide + blend * (u * cosTurn - v * sinTurn - slowSide);
    if (next == 0) rate = lateral = 0;

    const double end = yaw + turn;
    const double s = std::sin(yaw), c = std::cos(yaw), s1 = std::sin(end), c1 = std::cos(end);
    output[0] = x + 0.5 * dt * (horizontal * (s * velocity + s1 * next) + c * side + c1 * lateral)
              + cgZ * (s1 - s);
    output[1] = z + 0.5 * dt * (-horizontal * (c * velocity + c1 * next) + s * side + s1 * lateral)
              - cgZ * (c1 - c);
    output[2] = std::remainder(end, 2.0 * std::acos(-1.0));
    output[3] = next;
    output[4] = wheelAngle;
    output[5] = lateral;
    output[6] = rate;
    return output;
}
