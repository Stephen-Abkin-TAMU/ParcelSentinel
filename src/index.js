import { cameraRoute } from './camera.js';
import { deviceRoute } from './device.js';
import { authRoute, session } from './auth.js';
export { CameraEvents } from './camera.js';

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const deviceResponse = await deviceRoute(request, env);
    if (deviceResponse) return deviceResponse;

    const authResponse = await authRoute(request, env);
    if (authResponse) return authResponse;

    const cameraResponse = await cameraRoute(request, env);
    if (cameraResponse) return cameraResponse;

    if (url.pathname === '/live' || url.pathname === '/live/' || url.pathname === '/live/index.html') {
      return new Response(null, { status: 302, headers: { Location: '/', 'Cache-Control': 'no-store' } });
    }
    const publicPaths = new Set(['/', '/index.html', '/favicon.svg', '/live/app.js', '/live/styles.css', '/assets/parcel-shield.png']);
    if (!publicPaths.has(url.pathname) && !await session(request, env)) {
      if (url.pathname.startsWith('/api/')) return Response.json({ error: 'Sign in with Google.' }, { status: 401, headers: { 'Cache-Control': 'no-store' } });
      return new Response(null, { status: 302, headers: { Location: '/', 'Cache-Control': 'no-store' } });
    }

    if (url.pathname === "/api/secret-check") {
      const configured = Boolean(env.TEST_SECRET);

      return Response.json({
        configured,
        message: configured
          ? "Backend secret is configured."
          : "Backend secret is not configured yet."
      });
    }

    const response = await env.ASSETS.fetch(request);
    const result = new Response(response.body, response);
    result.headers.set('Cache-Control', 'private, no-store');
    result.headers.set('X-Content-Type-Options', 'nosniff');
    result.headers.set('Referrer-Policy', 'strict-origin-when-cross-origin');
    result.headers.set('Cross-Origin-Opener-Policy', 'same-origin-allow-popups');
    result.headers.set('X-Frame-Options', 'DENY');
    return result;
  }
};
