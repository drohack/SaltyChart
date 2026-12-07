import prisma from '../db';

/** Write one `AppConfig` row, creating it on first use. */
export async function setAppConfig(key: string, value: string): Promise<void> {
  await prisma.appConfig.upsert({
    where: { key },
    update: { value },
    create: { key, value },
  });
}
