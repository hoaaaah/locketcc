// Xoá header cache-condition để RevenueCat luôn trả 200 (không 304)
const h = $request.headers;
['If-None-Match', 'if-none-match', 'If-Modified-Since', 'if-modified-since', 'X-RevenueCat-ETag', 'x-revenuecat-etag']
  .forEach((k) => { if (k in h) delete h[k]; });
h['Cache-Control'] = 'no-cache';
$done({ headers: h });
