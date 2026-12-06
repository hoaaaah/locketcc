// Locket Gold — script Loon/Shadowrocket (RevenueCat response)
// Dùng cho module .plugin, không cần VPS.

const GOLD_PRODUCT = 'com.locket02.premium.yearly';
const EXPIRES = '2099-12-18T01:04:17Z';
const PURCHASE = '2025-09-02T01:04:17Z';

function subObj() {
  return {
    is_sandbox: false,
    ownership_type: 'PURCHASED',
    billing_issues_detected_at: null,
    period_type: 'normal',
    expires_date: EXPIRES,
    grace_period_expires_date: null,
    unsubscribe_detected_at: null,
    original_purchase_date: PURCHASE,
    purchase_date: PURCHASE,
    store: 'app_store',
  };
}

function entObj(productId) {
  return {
    grace_period_expires_date: null,
    purchase_date: PURCHASE,
    product_identifier: productId,
    expires_date: EXPIRES,
  };
}

let body = $response.body;
if (body) {
  try {
    const obj = JSON.parse(body);
    if (obj && obj.subscriber) {
      const ua = ($request.headers['User-Agent'] || $request.headers['user-agent'] || '').toLowerCase();
      const key = ua.indexOf('locket') >= 0 ? 'Gold' : 'pro';

      obj.subscriber.entitlements = obj.subscriber.entitlements || {};
      obj.subscriber.subscriptions = obj.subscriber.subscriptions || {};

      obj.subscriber.subscriptions[key] = subObj();
      obj.subscriber.subscriptions[GOLD_PRODUCT] = subObj();
      obj.subscriber.entitlements[key] = entObj(key);

      body = JSON.stringify(obj);
    }
  } catch (e) {}
}

$done({ body });
