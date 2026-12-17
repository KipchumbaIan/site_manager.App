import { Directory, Filesystem } from '@capacitor/filesystem';
import { Share } from '@capacitor/share';

function blobAsBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1]);
    reader.onerror = () => reject(reader.error || new Error('Could not read the exported file.'));
    reader.readAsDataURL(blob);
  });
}

window.NativeFileDownloads = {
  async save(blob, filename) {
    const file = await Filesystem.writeFile({
      path: filename,
      data: await blobAsBase64(blob),
      directory: Directory.Cache,
    });
    await Share.share({
      title: filename,
      files: [file.uri],
      dialogTitle: 'Save or share report',
    });
  },
};
