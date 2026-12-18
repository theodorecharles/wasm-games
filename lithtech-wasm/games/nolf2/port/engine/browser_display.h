#pragma once

// Keep SDL startup, the render-mode list and profile-driven changes in sync.
struct BrowserMode { int width, height; };
static const BrowserMode browserModes[] = {
    {640,480}, {800,600}, {1024,768}, {1280,720}, {1920,1080}
};
static const int browserModeCount = sizeof(browserModes) / sizeof(browserModes[0]);

// The original interface lays out controls on a 640x480 reference plane.
// Use the same centered area for UI drawing and absolute pointer events.
static inline int browserUIWidth(int height) { return height * 4 / 3; }
static inline int browserUIOffset(int width, int height) { return (width - browserUIWidth(height)) / 2; }
static inline float browserWorldScale(int width,int height) {
    return width / float(browserUIWidth(height));
}

static int browserModeIndex(int width, int height)
{
	for (int i=0; i<browserModeCount; ++i)
		if (browserModes[i].width == width && browserModes[i].height == height) return i;
	return 0;
}

struct BrowserPacer {
	double next;
	int fps;
	BrowserPacer() : next(0),fps(60) {}
	void set(int target) {
		fps = target == 30 || target == 120 ? target : 60;
		next = 0;
	}
	bool due(double now) {
		if (now + .25 < next) return false;
		const double period = 1000.0/fps;
		// Carry fractional deadlines across refresh intervals, never repay
		// accumulated time after a hidden tab or long synchronous read.
		if (!next || now-next >= period) next=now;
		next+=period;
		return true;
	}
};
