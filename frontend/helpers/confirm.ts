import { Alert, Platform } from 'react-native';

/**
 * Ask before a consequential action. Alert buttons do nothing on react-native-web, so the
 * web build uses the browser's confirm dialog. Never call Alert.alert with buttons directly.
 */
export function confirmAction({
  title,
  message,
  confirmText = 'Confirm',
  cancelText = 'Cancel',
  destructive = false,
}: {
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  destructive?: boolean;
}): Promise<boolean> {
  if (Platform.OS === 'web') {
    const ok = typeof window !== 'undefined' && typeof window.confirm === 'function'
      ? window.confirm(`${title}\n\n${message}`)
      : false;
    return Promise.resolve(ok);
  }
  return new Promise((resolve) => {
    Alert.alert(
      title,
      message,
      [
        { text: cancelText, style: 'cancel', onPress: () => resolve(false) },
        { text: confirmText, style: destructive ? 'destructive' : 'default', onPress: () => resolve(true) },
      ],
      { cancelable: true, onDismiss: () => resolve(false) },
    );
  });
}

export interface Choice<T extends string> {
  value: T;
  text: string;
  destructive?: boolean;
}

/**
 * Pick one of several actions (or null for cancel). On web, each choice is offered in turn
 * with the browser's confirm dialog, in the order given.
 */
export function chooseAction<T extends string>({
  title,
  message,
  choices,
  cancelText = 'Cancel',
}: {
  title: string;
  message: string;
  choices: Choice<T>[];
  cancelText?: string;
}): Promise<T | null> {
  if (Platform.OS === 'web') {
    if (typeof window === 'undefined' || typeof window.confirm !== 'function') return Promise.resolve(null);
    for (const choice of choices) {
      if (window.confirm(`${title}\n\n${message}\n\nOK: ${choice.text}`)) return Promise.resolve(choice.value);
    }
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    Alert.alert(
      title,
      message,
      [
        ...choices.map((c) => ({
          text: c.text,
          style: (c.destructive ? 'destructive' : 'default') as 'destructive' | 'default',
          onPress: () => resolve(c.value),
        })),
        { text: cancelText, style: 'cancel' as const, onPress: () => resolve(null) },
      ],
      { cancelable: true, onDismiss: () => resolve(null) },
    );
  });
}
