importScripts("./vendor/ecobr/sw-runtime.js");

const CACHE_NAME = "saude-br-v0.10.0-1";
const PRECACHE_URLS = [
  "./",
  "./index.html",
  "./styles.css",
  "./vendor/ecobr/tokens.css",
  "./vendor/ecobr/components.css",
  "./vendor/ecobr/theme-init.js",
  "./vendor/ecobr/prefs.js",
  "./vendor/ecobr/eco-shell.js",
  "./vendor/ecobr/report-core.js",
  "./vendor/ecobr/share-state-core.js",
  "./vendor/ecobr/shared-state-core.js",
  "./vendor/ecobr/qrcode.js",
  "./vendor/ecobr/pii-guard.js",
  "./vendor/ecobr/decimal-math.js",
  "./vendor/ecobr/compare-core.js",
  "./vendor/ecobr/webmcp-core.js",
  "./vendor/ecobr/sw-runtime.js",
  "./vendor/ecobr/catalog-loader.js",
  "./vendor/ecobr/text-params.js",
  "./vendor/ecobr/ecosystem.json",
  "./js/core.js",
  "./js/shell.js",
  "./js/catalog.js",
  "./js/report.js",
  "./js/medicamentos.js",
  "./js/cnes.js",
  "./js/sus.js",
  "./js/ans.js",
  "./js/vacinas.js",
  "./js/paciente.js",
  "./js/webmcp.js",
  "./js/app-helpers.js",
  "./js/app.js",
  "./data/params.json",
  "./manifest.webmanifest",
  "./llms.txt",
  "./llms-full.txt",
  "./og-image.png",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/icon-maskable-512.png",
];

const SHARD_CACHES = [
  "saude-br-meds-shards-v1",
  "saude-br-cnes-shards-v1",
  "saude-br-pfpb-shards-v1",
  "saude-br-ans-rol-v1",
  "saude-br-ans-operadoras-v1",
  "saude-br-sigtap-opm-v1",
  "saude-br-conitec-pcdts-v1",
];

self.EcoBrSw.registerServiceWorker(self, {
  cachePrefix: "saude-br-",
  cacheName: CACHE_NAME,
  extraKeepCaches: SHARD_CACHES,
  precacheUrls: PRECACHE_URLS,
  bypassPathPrefixes: [
    "/data/cnes/",
    "/data/meds/",
    "/data/pfpb/",
    "/data/ans/",
    "/data/sigtap/",
    "/data/conitec/",
  ],
  offlineRedirectSingleSlug: true,
  networkFirstMatcher: (url) => {
    const p = url.pathname;
    return (
      p.endsWith("/") ||
      p.endsWith("/index.html") ||
      p.endsWith("/styles.css") ||
      p.includes("/js/") ||
      p.includes("/vendor/ecobr/") ||
      p.endsWith("/data/params.json")
    );
  },
});
