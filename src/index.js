export default {
  async fetch(request, env) {
    const url = new URL(request.url);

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
