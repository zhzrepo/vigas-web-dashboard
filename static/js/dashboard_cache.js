const DashboardCache = (() => {
  function cacheURL(key) {
    return `/api/cache/${encodeURIComponent(key)}`;
  }

  async function get(key) {
    try {
      const data = await getJSON(cacheURL(key));
      if (!data.ok) {
        console.warn("Backend cache get failed:", data.message || data);
        return null;
      }
      return data.value ?? null;
    } catch (err) {
      console.warn("Backend cache get failed:", err);
      return null;
    }
  }

  async function set(key, value) {
    try {
      const data = await postJSON(cacheURL(key), {value});
      if (!data.ok) console.warn("Backend cache set failed:", data.message || data);
    } catch (err) {
      console.warn("Backend cache set failed:", err);
    }
  }

  async function clear() {
    try {
      const res = await fetch("/api/cache/current", {
        method: "DELETE",
        headers: sessionHeaders()
      });
      const data = await res.json();
      if (!data.ok) console.warn("Backend cache clear failed:", data.message || data);
    } catch (err) {
      console.warn("Backend cache clear failed:", err);
    }
  }

  return {get, set, clear};
})();

