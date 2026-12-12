import * as React from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

export function AuthCard({ title, description, children, wide = false }: {
  title: string;
  description?: React.ReactNode;
  children: React.ReactNode;
  wide?: boolean;
}) {
  return (
    <main className="grid min-h-full place-items-center bg-muted/60 p-6">
      <div className={wide ? 'w-full max-w-xl' : 'w-full max-w-sm'}>
        <p className="mb-4 text-center text-sm font-semibold tracking-wide text-muted-foreground">TWIN TRADES ADMIN</p>
        <Card>
          <CardHeader>
            <CardTitle className="text-xl">{title}</CardTitle>
            {description ? <CardDescription>{description}</CardDescription> : null}
          </CardHeader>
          <CardContent>{children}</CardContent>
        </Card>
      </div>
    </main>
  );
}
