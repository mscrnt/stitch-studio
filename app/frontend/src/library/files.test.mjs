import assert from 'node:assert/strict';
import test from 'node:test';
import { groupFiles } from './files.ts';

const file = (path) => ({ name: path.split('/').at(-1), webkitRelativePath: path.includes('/') ? path : '' });
const shape = files => {
  const { groups, left } = groupFiles(files.map(file), 'Pictures');
  return { groups: groups.map(group => [group.name, group.kind, group.files.map(item => item.name)]), left: left.map(item => item.name) };
};

test('each PDF and each text is a pattern, chosen pictures are the pages of one', () => {
  assert.deepEqual(shape(['b.PDF', 'a.pdf', 'whale.md', 'page-10.png', 'page-2.webp', 'page-1.JPG']), {
    groups: [['b.PDF', 'pdf', ['b.PDF']], ['a.pdf', 'pdf', ['a.pdf']], ['whale.md', 'text', ['whale.md']],
      ['Pictures', 'images', ['page-1.JPG', 'page-2.webp', 'page-10.png']]],
    left: [],
  });
});

test('the pictures of each subfolder are one pattern, with the name of the folder', () => {
  assert.deepEqual(shape(['My/1.jpg', 'My/Shawl/2.jpg', 'My/Shawl/1.jpg', 'My/Shawl/notes.txt', 'My/Hat/Back/1.jpg']).groups, [
    ['My', 'images', ['1.jpg']], ['Shawl', 'images', ['1.jpg', '2.jpg']], ['notes.txt', 'text', ['notes.txt']], ['Back', 'images', ['1.jpg']]]);
});

test('files of the same name stay apart, and nothing is left out silently', () => {
  const found = shape(['My/A/pattern.pdf', 'My/B/pattern.pdf', 'letter.docx', 'noextension', '.DS_Store']);
  assert.equal(found.groups.length, 2);
  assert.deepEqual(found.left, ['letter.docx', 'noextension']);
  assert.equal(shape(['pattern.pdf', 'pattern.pdf']).groups.length, 2);
});
