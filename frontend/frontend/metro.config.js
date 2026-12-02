const http = require('node:http');
const https = require('node:https');
const { getDefaultConfig } = require('expo/metro-config');

module.exports = (() => {
  const config = getDefaultConfig(__dirname);
  const { transformer, resolver } = config;
  const prevEnhance = config.server?.enhanceMiddleware;

  config.transformer = {
    ...transformer,
    babelTransformerPath: require.resolve('react-native-svg-transformer/expo'),
  };
  config.resolver = {
    ...resolver,
    assetExts: resolver.assetExts.filter((ext) => ext !== 'svg'),
    sourceExts: [...resolver.sourceExts, 'svg'],
  };
  config.server = {
    ...config.server,
    enhanceMiddleware: (metroMiddleware, metroServer) => {
      const nextMiddleware = prevEnhance ? prevEnhance(metroMiddleware, metroServer) : metroMiddleware;
      return (req, res, next) => {
        if (req.url && (req.url === '/healthz' || req.url.startsWith('/api/'))) {
          const targetBase = (process.env.EXPO_INTERNAL_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
          const targetUrl = new URL(req.url, targetBase);
          const client = targetUrl.protocol === 'https:' ? https : http;
          const headers = { ...req.headers, host: targetUrl.host };
          if (headers.origin) {
            headers.origin = targetUrl.origin;
          }
          const proxyReq = client.request(
            targetUrl,
            { method: req.method, headers },
            (proxyRes) => {
              res.writeHead(proxyRes.statusCode || 502, proxyRes.headers);
              proxyRes.pipe(res);
            },
          );
          proxyReq.setTimeout(120000, () => {
            proxyReq.destroy(new Error('Backend proxy timeout'));
          });
          proxyReq.on('error', (err) => {
            console.error('Metro proxy error:', req.url, err?.message || err);
            if (!res.headersSent) {
              res.writeHead(502, { 'Content-Type': 'application/json' });
            }
            res.end(JSON.stringify({ detail: 'Локальный сервер недоступен через прокси Metro' }));
          });
          req.pipe(proxyReq);
          return;
        }
        return nextMiddleware(req, res, next);
      };
    },
  };

  return config;
})();
