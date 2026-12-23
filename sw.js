const CACHE_NAME='santhi-booking-admin-v7';
const CORE=['/','/manifest.json','/hospital-logo.svg'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE_NAME).then(c=>c.addAll(CORE)));self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE_NAME).map(k=>caches.delete(k)))));self.clients.claim()});
self.addEventListener('fetch',e=>{
  const url=new URL(e.request.url);
  if(e.request.method!=='GET' || url.pathname.startsWith('/api/') || url.pathname==='/admin') return;
  e.respondWith(fetch(e.request).then(response=>{
    if(response.ok && url.origin===self.location.origin){const copy=response.clone();caches.open(CACHE_NAME).then(cache=>cache.put(e.request,copy));}
    return response;
  }).catch(()=>caches.match(e.request).then(cached=>cached||Response.error())));
});
