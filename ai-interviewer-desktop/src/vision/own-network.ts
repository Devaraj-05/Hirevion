/**
 * MediaPipe finds faces and phones in the candidate's own pictures, and reports to Google once a
 * minute how it is used: which model, how often, how fast. It has no switch for that, and Google
 * leaves it to the app to ask people first. We don't ask, so nothing goes out: a worker that
 * looks at pictures reaches the place it came from, and nothing else. MediaPipe takes a report
 * that can't be sent quietly, and stops reporting.
 */
export function onlyOwnNetwork(
  scope: { fetch: typeof fetch; location: { origin: string; href: string } } = self,
): void {
  const own = scope.fetch.bind(scope);
  scope.fetch = async (input, init) => {
    const { origin } = new URL(input instanceof Request ? input.url : input, scope.location.href);
    if (origin !== scope.location.origin) throw new TypeError(`not sent to ${origin}`);
    return own(input, init);
  };
}
