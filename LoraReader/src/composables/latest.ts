import { ref, shallowRef, onScopeDispose } from 'vue'
import { libraryChanged, message } from '../api'
export function useLatest<T>() {
  const data = shallowRef<T>(),
    loading = ref(false),
    error = ref('')
  let generation = 0
  function clear() {
    generation++
    data.value = undefined
    loading.value = false
    error.value = ''
  }
  onScopeDispose(clear)
  async function load(read: () => Promise<T>) {
    clear()
    const turn = generation
    loading.value = true
    try {
      const value = await read()
      if (turn === generation) {
        data.value = value
        return value
      }
    } catch (e) {
      if (turn === generation && !libraryChanged(e)) error.value = message(e)
    } finally {
      if (turn === generation) loading.value = false
    }
  }
  return { data, loading, error, load, clear }
}
