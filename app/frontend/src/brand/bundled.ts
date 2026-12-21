import iconSource from '../assets/brand/stitch-studio-icon.svg?raw';
import logoSource from '../assets/brand/stitch-studio-logo.svg?raw';
import { readBrandArt } from './art.ts';

/** The square icon and the wide logo exactly as the owner supplied them. */
export const BRAND_ICON = readBrandArt(iconSource);
export const BRAND_LOGO = readBrandArt(logoSource);
