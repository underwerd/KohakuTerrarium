import { useHostsStore } from "@/stores/hosts"
import { configAPI } from "@/utils/api"

import {
  MODEL_INVENTORY_FRESH_MS,
  _resetModelInventoryForTests,
  createModelInventory,
} from "./modelInventory"

// Dashboard binding of the one host-neutral inventory: the cache key is the
// active host, so switching hosts invalidates the directory instead of leaking
// the previous host's models. The Extension binds the same factory to its own
// session/ready ownership key through the public seam.
export { MODEL_INVENTORY_FRESH_MS, _resetModelInventoryForTests }

export function useModelInventory() {
  const hosts = useHostsStore()
  const inventory = createModelInventory({ getHostKey: () => hosts.activeHostId || "_same_origin" })
  return {
    ...inventory,
    async syncCliModels(force) {
      const host = hosts.activeHostId
      try {
        const report = await configAPI.syncCliModels(force)
        if (host !== hosts.activeHostId) return null
        if (force || report) {
          await inventory.ensureLoaded()
          if (host === hosts.activeHostId) await inventory.refresh()
        }
        return report
      } catch (err) {
        if (force && host === hosts.activeHostId) await inventory.refresh()
        throw err
      }
    },
  }
}
