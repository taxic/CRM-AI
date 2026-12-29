import type { MetadataRoute } from "next";

/**
 * Makes the app installable on a phone's home screen (served as
 * /manifest.webmanifest). Chrome needs a name, 192px and 512px icons, a start
 * URL and a display mode; "maskable" icons fill Android's round icon shapes.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Personal Operations",
    short_name: "Personal Ops",
    description: "Your tasks, calendar, people and assistant, running at home",
    start_url: "/today",
    scope: "/",
    display: "standalone",
    background_color: "#f6f7f9",
    theme_color: "#ffffff",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/maskable-192.png", sizes: "192x192", type: "image/png", purpose: "maskable" },
      { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
