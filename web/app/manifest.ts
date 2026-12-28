import type { MetadataRoute } from "next";

/** The name and pictures that a phone or a browser uses when the page is kept on a home screen. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Bookhound", short_name: "Bookhound", description: "Finds the right data in your own books and documents.",
    start_url: "/", display: "browser", background_color: "#f8f9fa", theme_color: "#ffffff",
    icons: [
      { src: "/icons/badge-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/badge-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
