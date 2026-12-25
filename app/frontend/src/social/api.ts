/** Profiles, posts, follows, likes and comments. Online only: nothing of it is kept in this browser, and nothing waits to be sent. */
import { ApiError, isOver, isUnreachable, request, send } from '../projects/api.ts';
import {previewUrl} from '../utils/preview.mjs';
import { type Translate } from '../projects/text.ts';

export type Audience = 'private' | 'selected' | 'followers' | 'public';
export const AUDIENCES: Audience[] = ['private', 'selected', 'followers', 'public'];
export type Visibility = 'private' | 'members' | 'public';
export const VISIBILITIES: Visibility[] = ['private', 'members', 'public'];

/** Who somebody is to others: their account's username, a preferred name if they chose one, and their picture.
 * `avatar` changes with every new picture. */
export interface Person { id: string; username: string; name: string; avatar: number | null }
/** The name to show: the preferred one, or else the username. */
export const named = (who: { username: string; name: string | null }): string => who.name || who.username;
/** Whether the name shown is a preferred one, so the username belongs beside it. The server sends the username as the name otherwise. */
export const nicknamed = (who: { username: string; name: string | null }): boolean => !!who.username && named(who) !== who.username;
export interface Picture { id: string; width: number; height: number; alt: string }
export interface Comment { id: string; author: Person; body: string; created_at: string; updated_at: string; mine: boolean; version?: number; held?: boolean }
export interface Post {
  id: string; author: Person; body: string; audience: Audience; created_at: string; media: Picture[]; likes: number; comments: number; mine: boolean;
  /** When its author last changed its words, or null. */
  edited_at: string | null;
  liked?: boolean;
  /** Only for its author. */
  state?: 'published' | 'withdrawn'; version?: number; people?: Person[]; broadened_from?: string | null;
  /** Hidden by an administrator: only its author sees it, and is told. */
  held?: boolean;
  patterns?: PostPattern[];
}
export interface PostPattern {id:string;title:string;file_type:string;credit:Record<string,unknown>[];files:{id:string;filename:string;media_type:string;size:number;role:string}[]}
export type PatternChoice={recipe_id:string;basis?:string;statement?:string}|{post_pattern:string};
export const previewPatterns=(patterns:PatternChoice[],audience:Audience,people?:string[])=>request<{preview:string;patterns:PostPattern[]}>('POST','/social/pattern-preview',{patterns,audience,...(audience==='selected'?{people}: {})},60_000);
export interface Full extends Post { thread: Comment[] }
export interface Page { posts: Post[]; next: string | null }
/** ST-172: whether the profile shows the Gravatar picture of the verified address until a picture of one's own is added. */
export type GravatarStatus = 'off' | 'shown' | 'none' | 'unavailable' | 'pending' | 'own_picture' | 'needs_address';
export interface Gravatar { enabled: boolean; available: boolean; status: GravatarStatus;
  /** ST-183: false when this server asks Gravatar for nothing; then only the letter stands in. */
  offered?: boolean }
/** ST-183: what stands in for a missing picture: a random one that Gravatar draws, of one of these kinds, or the first letter. */
export type AvatarStyle = 'identicon' | 'retro' | 'monsterid' | 'robohash' | 'wavatar' | 'letter';
export const AVATAR_STYLES: AvatarStyle[] = ['identicon', 'retro', 'monsterid', 'robohash', 'wavatar', 'letter'];
export interface Profile { id: string; username: string; name: string; preferred_name: string | null; bio: string; visibility: Visibility; state: 'on' | 'off'; avatar: number | null; version: number;
  /** A picture of one's own; `avatar` is also set while a Gravatar picture stands in for it. */
  own_avatar?: boolean; gravatar?: Gravatar; avatar_style?: AvatarStyle }
export interface Counts { posts: number; published: number; pictures: number; comments: number; likes: number; followers: number; following: number; requests: number; waiting: number }
export interface Mine { profile: Profile | null; counts: Counts | null; held?: boolean; limits: { body: number; pictures: number; comment: number; bio: number; name: number } }
export interface PersonPage extends Page { person: Person; open: boolean; mine: boolean; bio?: string; following?: 'none' | 'pending' | 'approved' }
export interface Follow { request: string; state: 'pending' | 'approved'; person: Person; since: string }
export interface Follows { requests: Follow[]; followers: Follow[]; following: Follow[] }
export interface Waiting { id: string; width: number; height: number; expires_at: string }
export interface ProjectPhoto { project_id: string; photo_id: string; project: string; width: number; height: number }
/** Where a picture of a new post comes from, and the words that describe it. */
export type Source = ({ upload: string } | { project_photo: [string, string] } | { post_media: string }) & { alt?: string };

const at = encodeURIComponent;
export const mine = () => request<Mine>('GET', '/social/me');
export const saveProfile = (body: { version: number; preferred_name: string | null; bio: string; visibility: Visibility; avatar_style?: AvatarStyle }) => request<Mine>('PUT', '/social/me', body);
export const setState = (state: 'on' | 'off') => request<Mine>('PUT', '/social/me/state', { state });
export const leave = (id: string) => request<Mine>('POST', '/social/me/delete', { id });
export function setAvatar(file: Blob): Promise<Mine> {
  const body = new FormData();
  body.append('file', file, 'picture');
  return send<Mine>('/social/me/avatar', body);
}
export const removeAvatar = () => request<Mine>('DELETE', '/social/me/avatar');
export const setGravatar = (enabled: boolean, version: number) => request<Mine>('PUT', '/social/me/gravatar', { enabled, version }, 20_000);
export const exportAddress = '/api/social/me/export';

/** ST-164: what a timeline holds (Feed, Following, My Posts) and in which order. A place in the list (`before`) belongs
 * to its order: the server refuses one from another order. */
export type View = 'all' | 'following' | 'mine';
export type Sort = 'newest' | 'liked' | 'oldest';
export const VIEWS: readonly View[] = ['all', 'following', 'mine'];
export const SORTS: readonly Sort[] = ['newest', 'liked', 'oldest'];
export const timeline = (view: View, before?: string | null, sort: Sort = 'newest') =>
  request<Page>('GET', `/social/timeline?view=${view}&sort=${sort}${before ? `&before=${at(before)}` : ''}`);
/** What people liked or answered most lately, of what one may see (the server says over how many days). */
export const trending = () => request<{ posts: Post[]; days: number }>('GET', '/social/trending');
/** Posts of a later page that a page before already showed, as when likes moved them meanwhile, are shown once. */
export const joined = (shown: Post[], more: Post[]): Post[] => {
  const known = new Set(shown.map(item => item.id));
  return [...shown, ...more.filter(item => !known.has(item.id))];
};
export const post = (id: string) => request<Full>('GET', `/social/posts/${at(id)}`);
/** The same `op_id` again makes no second post. */
export const publish = (body: { op_id: string; audience: Audience; people?: string[]; body: string; pictures: Source[]; broadened_from?: string;patterns?:PatternChoice[];pattern_preview?:string }) =>
  request<Full>('POST', '/social/posts', body, 60_000);
export const narrow = (id: string, body: { version: number; audience: Audience; people?: string[] }) => request<Full>('PUT', `/social/posts/${at(id)}/audience`, body);
/** The words only. The same words again are done already, also after a lost answer. */
export const changeWords = (id: string, body: { version: number; body: string }) => request<Full>('PUT', `/social/posts/${at(id)}/body`, body);
export const withdraw = (id: string) => request<Full>('POST', `/social/posts/${at(id)}/withdraw`);
export const remove = (id: string) => request<{ removed: string }>('DELETE', `/social/posts/${at(id)}`);
export const like = (id: string, liked: boolean) => request<Post>('PUT', `/social/posts/${at(id)}/like`, { liked });
export const comment = (id: string, op_id: string, body: string) => request<Full>('POST', `/social/posts/${at(id)}/comments`, { op_id, body });
export const changeComment = (id: string, version: number, body: string) => request<Full>('PUT', `/social/comments/${at(id)}`, { version, body });
export const removeComment = (id: string) => request<{ removed: string }>('DELETE', `/social/comments/${at(id)}`);

export const person = (id: string, before?: string | null) => request<PersonPage>('GET', `/social/people/${at(id)}${before ? `?before=${at(before)}` : ''}`);
export const follow = (id: string, following: boolean) => request<{ following: 'none' | 'pending' | 'approved' }>('PUT', `/social/people/${at(id)}/follow`, { following });
export const follows = () => request<Follows>('GET', '/social/follows');
export const decide = (request_: string, decision: 'approve' | 'decline' | 'remove') => request<Follows>('POST', `/social/follows/${at(request_)}`, { decision });

export function uploadPicture(file: Blob, op_id: string): Promise<Waiting> {
  const body = new FormData();
  body.append('file', file, 'picture');
  body.append('op_id', op_id);
  return send<Waiting>('/social/uploads', body);
}
export const forgetPicture = (id: string) => request<{ removed: string }>('DELETE', `/social/uploads/${at(id)}`);
export const projectPhotos = () => request<{ photos: ProjectPhoto[] }>('GET', '/social/project-photos').then(answer => answer.photos);

// Addresses of pictures. Each is checked by the server every time, also when the browser has it already.
export const mediaAddress = (id: string, side: 'full' | 'small', guest = false) => previewUrl(`/api/${guest ? 'public/' : ''}social/media/${at(id)}/${side}`);
/** ST-183: one's own random picture of one kind, to see it before choosing it. */
export const randomPictureAddress = (style: AvatarStyle) => previewUrl(`/api/social/me/random-pictures/${style}`);
export const avatarAddress = (who: Person, guest = false) => previewUrl(`/api/${guest ? 'public/' : ''}social/people/${at(who.id)}/avatar?v=${who.avatar}`);
export const waitingAddress = (id: string) => previewUrl(`/api/social/uploads/${at(id)}/small`);
export const projectPhotoAddress = (photo: ProjectPhoto) => previewUrl(`/api/projects/${at(photo.project_id)}/photos/${at(photo.photo_id)}/small`);

// ── Before the sign-in ───────────────────────────────────────────────────────

/** For guests: sends no sign-in, also if this browser has one, and keeps nothing. */
async function look<T>(path: string): Promise<T> {
  let response: Response;
  try {
    response = await window.fetch(`/api/public/social${path}`, { credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(20_000) });
  } catch { throw new ApiError(0, 'unreachable', 'No connection'); }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  if (!data?.detail) throw new ApiError(0, 'unreachable', response.statusText);
  throw new ApiError(response.status, data.detail.code ?? `http_${response.status}`, data.detail.message ?? '');
}
export const guestTimeline = (before?: string | null) => look<Page>(`/timeline${before ? `?before=${at(before)}` : ''}`);
export const guestPost = (id: string) => look<Full>(`/posts/${at(id)}`);
export const guestPerson = (id: string, before?: string | null) => look<PersonPage>(`/people/${at(id)}${before ? `?before=${at(before)}` : ''}`);

/** Nobody knows whether the server did it. Asking again with the same request is safe. */
export const isUnsure = (error: unknown) => isUnreachable(error) || isOver(error);
const OWN = new Set(['social_not_member', 'social_not_public', 'social_profile_needed', 'social_post_not_found', 'social_person_not_found', 'social_media_not_found',
  'social_upload_not_found', 'social_uploads_full', 'social_comment_not_found', 'social_comments_full', 'social_follow_not_found', 'social_post_withdrawn',
  'audience_broader', 'operation_reused', 'stale', 'photo_not_found', 'photo_too_large', 'unreadable_photo', 'social_post_held',
  'post_pattern_limit','post_patterns_changed','publication_not_permitted','publication_credit_private','verified_email_needed']);

/** What went wrong, in words for the person. */
export function explain(error: unknown, t: Translate, unsure = 'socialUnsure'): string {
  if (isUnsure(error)) return t(unsure);
  if (!(error instanceof ApiError)) return t('projectActionFailed');
  return t(OWN.has(error.code) ? `socialError_${error.code}` : 'projectActionFailed');
}
