/** The parts of the app context that projects use, typed here because the context itself is still JavaScript. */
import { useApp as useAppContext } from '../utils/AppContext.jsx';
import type { Translate } from './text.ts';

export const useApp = useAppContext as unknown as () => { t: Translate; language: string; user: { id: string }; logout: () => void };
