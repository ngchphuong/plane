/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useUser, useUserPermissions } from "@/hooks/store/user";

export function useWorkLogPermissions(projectId: string | undefined) {
  const { allowPermissions } = useUserPermissions();
  const isAdmin =
    !!projectId && allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, undefined, projectId);
  const canLog =
    isAdmin ||
    (!!projectId && allowPermissions([EUserPermissions.MEMBER], EUserPermissionsLevel.PROJECT, undefined, projectId));
  return { canLog, isAdmin };
}

export function useCanEditWorkItemTime(projectId: string | undefined, assigneeIds?: string[] | null): boolean {
  const { data: user } = useUser();
  const { canLog, isAdmin } = useWorkLogPermissions(projectId);
  return !!user && (isAdmin || (canLog && !!assigneeIds?.includes(user.id)));
}
