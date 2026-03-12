#!/usr/bin/env python3
"""Скрипт для очистки дубликатов документов из векторной БД"""
import chromadb
from backend.config import settings
from collections import defaultdict

def cleanup_duplicates():
    """Удаляет дубликаты документов из векторной БД"""
    print("🧹 Начинаем очистку дубликатов...")
    
    # Подключаемся к Chroma
    client = chromadb.PersistentClient(path=settings.vector_db_path)
    collection = client.get_collection(settings.vector_db_collection)
    
    total_count = collection.count()
    print(f"📊 Всего документов в БД: {total_count}")
    
    # Получаем все документы
    print("📥 Загружаем все документы...")
    all_results = collection.get(limit=total_count)
    
    # Группируем по file_name + document_type
    files_dict = defaultdict(list)
    
    for doc_id, metadata in zip(all_results['ids'], all_results['metadatas']):
        file_name = metadata.get('file_name', 'unknown')
        doc_type = metadata.get('document_type', 'unknown')
        doc_id_meta = metadata.get('doc_id', 'unknown')
        
        # Используем комбинацию file_name + document_type как ключ
        key = f"{doc_type}:{file_name}"
        files_dict[key].append({
            'id': doc_id,
            'doc_id': doc_id_meta,
            'metadata': metadata
        })
    
    print(f"📁 Найдено уникальных файлов: {len(files_dict)}")
    
    # Находим дубликаты - для каждого файла оставляем только один doc_id
    doc_ids_to_keep = set()
    doc_ids_to_remove = set()
    
    for key, docs in files_dict.items():
        if len(docs) == 0:
            continue
            
        # Группируем по doc_id
        doc_id_groups = defaultdict(list)
        for doc in docs:
            doc_id_groups[doc['doc_id']].append(doc['id'])
        
        # Оставляем только первый doc_id (самый старый по времени создания)
        # Остальные считаем дубликатами
        unique_doc_ids = list(doc_id_groups.keys())
        if len(unique_doc_ids) > 1:
            print(f"  ⚠️  Файл '{key}' имеет {len(unique_doc_ids)} разных doc_id")
            # Оставляем первый doc_id, остальные удаляем
            main_doc_id = unique_doc_ids[0]
            doc_ids_to_keep.add(main_doc_id)
            for doc_id_to_remove in unique_doc_ids[1:]:
                doc_ids_to_remove.add(doc_id_to_remove)
                # Добавляем все ID чанков этого doc_id в список на удаление
                doc_ids_to_remove.update(doc_id_groups[doc_id_to_remove])
        else:
            # Только один doc_id - все нормально
            doc_ids_to_keep.add(unique_doc_ids[0])
    
    # Теперь удаляем все чанки с doc_id из списка удаления
    if doc_ids_to_remove:
        print(f"\n🗑️  Удаляем дубликаты для {len(doc_ids_to_remove)} doc_id...")
        
        # Получаем все ID чанков для удаления
        ids_to_delete = []
        for doc_id, metadata in zip(all_results['ids'], all_results['metadatas']):
            doc_id_meta = metadata.get('doc_id', 'unknown')
            if doc_id_meta in doc_ids_to_remove:
                ids_to_delete.append(doc_id)
        
        # Удаляем уникальные ID (без дубликатов)
        ids_to_delete = list(set(ids_to_delete))
        print(f"📋 Найдено {len(ids_to_delete)} чанков для удаления")
        
        # Удаляем батчами по 1000
        deleted_count = 0
        for i in range(0, len(ids_to_delete), 1000):
            batch = ids_to_delete[i:i+1000]
            try:
                collection.delete(ids=batch)
                deleted_count += len(batch)
                if deleted_count % 10000 == 0:
                    print(f"  ✅ Удалено {deleted_count} из {len(ids_to_delete)}")
            except Exception as e:
                print(f"  ⚠️  Ошибка при удалении батча: {e}")
        
        print(f"\n✅ Очистка завершена!")
        print(f"📊 Удалено чанков: {deleted_count}")
        print(f"📊 Осталось документов: {collection.count()}")
    else:
        print("\n✅ Дубликатов не найдено!")
    
    return len(doc_ids_to_remove) if doc_ids_to_remove else 0

if __name__ == "__main__":
    try:
        removed = cleanup_duplicates()
        print(f"\n🎉 Успешно обработано {removed} дубликатов doc_id")
    except Exception as e:
        print(f"\n❌ Ошибка при очистке: {e}")
        import traceback
        traceback.print_exc()
