import { cameraRoute } from './camera.js';
export { CameraEvents } from './camera.js';

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    const cameraResponse = await cameraRoute(request, env);
    if (cameraResponse) return cameraResponse;

    if (url.pathname === "/api/secret-check") {
      const configured = Boolean(env.TEST_SECRET);

      return Response.json({
        configured,
        message: configured
          ? "Backend secret is configured."
          : "Backend secret is not configured yet."
      });
    }

    return env.ASSETS.fetch(request);
  }
};
