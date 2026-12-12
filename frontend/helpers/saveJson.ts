import { Platform, Share } from 'react-native';

/** Hand a JSON document to the admin: a file download on the web, the share sheet on a
 * phone (mail it, save it to Files). Used for privacy exports only. */
export async function saveJson(fileName: string, data: unknown): Promise<void> {
  const text = JSON.stringify(data, null, 2);
  if (Platform.OS === 'web') {
    const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return;
  }
  await Share.share({ title: fileName, message: text });
}
