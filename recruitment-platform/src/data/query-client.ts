import {
  type InvalidateOptions,
  type InvalidateQueryFilters,
  QueryClient,
  type QueryKey,
} from "@tanstack/react-query";

/**
 * After a change, whatever is on screen is read again, a first load that is still under way
 * included. TanStack Query lets that one finish instead, and its answer may be from before the
 * change: a recruiter deactivated while the filtered list was loading stayed "Active" in it.
 */
export class AppQueryClient extends QueryClient {
  override async invalidateQueries<TTaggedQueryKey extends QueryKey = QueryKey>(
    filters?: InvalidateQueryFilters<TTaggedQueryKey>,
    options?: InvalidateOptions,
  ): Promise<void> {
    const firstLoads =
      filters?.refetchType === "none"
        ? [] // nothing would load them again
        : this.getQueryCache()
            .findAll({ ...filters, fetchStatus: "fetching" })
            .filter((query) => query.isActive() && query.state.data === undefined);
    if (firstLoads.length > 0) {
      await Promise.all(firstLoads.map((query) => query.cancel({ revert: true, silent: true })));
    }
    await super.invalidateQueries(filters, options);
  }
}
