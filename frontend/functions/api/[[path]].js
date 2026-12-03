export async function onRequest(context) {
  const apiOrigin = String(context.env.API_ORIGIN || '').trim()
  if (!apiOrigin) {
    return Response.json(
      { detail: 'The EDUstacked API origin is not configured for this deployment.' },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    )
  }

  let backend
  try {
    backend = new URL(apiOrigin)
    if (backend.protocol !== 'https:' || backend.pathname !== '/' || backend.search || backend.hash) {
      throw new Error('API_ORIGIN must be an HTTPS origin without a path.')
    }
  } catch {
    return Response.json(
      { detail: 'The EDUstacked API origin is invalid. Check the Pages API_ORIGIN setting.' },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    )
  }

  const incoming = new URL(context.request.url)
  const target = new URL(incoming.pathname + incoming.search, backend.origin)
  const headers = new Headers(context.request.headers)
  const clientIp = context.request.headers.get('CF-Connecting-IP')
  if (clientIp) headers.set('X-Forwarded-For', clientIp)

  const upstreamRequest = new Request(target, new Request(context.request, { headers }))
  const upstreamResponse = await fetch(upstreamRequest, { redirect: 'manual' })
  const responseHeaders = new Headers(upstreamResponse.headers)
  responseHeaders.set('Cache-Control', 'no-store, no-cache, max-age=0, must-revalidate')
  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: responseHeaders,
  })
}
