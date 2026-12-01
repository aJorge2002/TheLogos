import { createContext, useContext } from "react";
import { api } from "../api/client";

/** Where a chat's files are served from: the Library, or an incognito chat's own throwaway files. */
export type FileUrl = (id: number, download?: boolean) => string;

export const FileUrlContext = createContext<FileUrl>(api.libraryFileUrl);

export const useFileUrl = () => useContext(FileUrlContext);
