const baseUrl = (process.env.NEXT_PUBLIC_API_URL || (process.env.NODE_ENV === "production" ? "/api" : "http://localhost:8000")).replace(/\/$/, "");

export function apiUrl(path) {
  return `${baseUrl}${path}`;
}

export function wsUrl(path) {
  const url = new URL(apiUrl(path), window.location.origin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

export async function openPdfWithAuth(filename, pageNumber) {
  const token = localStorage.getItem("token");
  if (!token) throw new Error("Sign in to open this PDF");
  const tab = window.open("", "_blank");
  if (!tab) throw new Error("Allow popups to open this PDF");
  try {
    const base = apiUrl(`/documents/pdf/${encodeURIComponent(filename)}`);
    const response = await fetch(`${base}/info`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) throw new Error("Could not open PDF");
    const { parts } = await response.json();
    const chunks = [];
    for (let i = 0; i < parts; i++) {
      const part = await fetch(`${base}/parts/${i}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!part.ok) throw new Error("Could not open PDF");
      chunks.push(await part.arrayBuffer());
    }
    const objectUrl = URL.createObjectURL(new Blob(chunks, { type: "application/pdf" }));
    const target = `${objectUrl}${pageNumber ? `#page=${pageNumber}` : ""}`;
    tab.location.href = target;
    setTimeout(() => URL.revokeObjectURL(objectUrl), 5 * 60 * 1000);
  } catch (error) {
    tab?.close();
    throw error;
  }
}
