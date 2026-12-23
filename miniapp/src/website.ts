export function isWebsitePath(path: string): boolean {
  return path === '/web' || path.startsWith('/web/');
}
