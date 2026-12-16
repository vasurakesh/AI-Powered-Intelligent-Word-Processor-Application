import { api } from "../api/client";

/** Download a file from an authenticated API URL (keeps cookies, shows server errors). */
export async function downloadFile(url: string, fallbackName: string): Promise<void> {
  const response = await api.get(url.replace(/^\/api/, ""), { responseType: "blob", timeout: 300_000 });
  const disposition = String(response.headers["content-disposition"] || "");
  const match = disposition.match(/filename\*=UTF-8''([^;]+)/) || disposition.match(/filename="([^"]+)"/);
  const name = match ? decodeURIComponent(match[1]) : fallbackName;
  const blobUrl = URL.createObjectURL(response.data as Blob);
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 10_000);
}
