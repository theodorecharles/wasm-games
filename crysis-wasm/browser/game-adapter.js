// Use an explicit failure state if a network interruption prevents the
// framework adapter from loading, even before its error handlers can run.
import('./app.mjs').catch(error=>{
  console.error(error)
  window.launcherUnavailable()
})
