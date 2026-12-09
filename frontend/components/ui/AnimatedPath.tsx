import React from 'react';
import { Animated, Platform } from 'react-native';
import { Path, PathProps } from 'react-native-svg';

/**
 * An animatable SVG path. On the web, Animated adds `collapsable={false}` to the
 * component it wraps and react-native-svg passes that on to the DOM, which React
 * reports as an invalid attribute; this wrapper drops it there.
 */
const WebPath = React.forwardRef<Path, PathProps & { collapsable?: boolean }>(
  ({ collapsable: _collapsable, ...props }, ref) => <Path ref={ref} {...props} />,
);
WebPath.displayName = 'WebPath';

export const AnimatedPath = Animated.createAnimatedComponent(Platform.OS === 'web' ? WebPath : Path);
