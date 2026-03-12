#!/usr/bin/env python3
"""Финальная очистка дубликатов - оставляет только один doc_id для каждого файла"""
import chromadb
from backend.config import settings
from collections import defaultdict

def cleanup_final():
    """Удаляет все дубликаты, оставляя только один doc_id для каждого файла"""
    print("🧹 Финальная очистка дубликатов...")
    
    client = chromadb.PersistentClient(path=settings.vector_db_path)
    collection = client.get_collection(settings.vector_db_collection)
    
    total_count = collection.count()
    print(f"📊 Всего документов в БД: {total_count}")
    
    # Получаем все документы
    all_results = collection.get(limit=total_count)
    
    # Группируем по file_name + document_type
    files_dict = defaultdict(lambda: defaultdict(list))
    
    for doc_id, metadata in zip(all_results['ids'], all_results['metadatas']):
        file_name = metadata.get('file_name', 'unknown')
        doc_type = metadata.get('document_type', 'unknown')
        doc_id_meta = metadata.get('doc_id', 'unknown')
        
        key = f"{doc_type}:{file_name}"
        files_dict[key][doc_id_meta].append(doc_id)
    
    print(f"📁 Найдено уникальных файлов: {len(files_dict)}")
    
    # Для каждого файла оставляем только первый doc_id
    ids_to_delete = []
    
    for key, doc_id_groups in files_dict.items():
        unique_doc_ids = list(doc_id_groups.keys())
        if len(unique_doc_ids) > 1:
            print(f"  ⚠️  Файл '{key}' имеет {len(unique_doc_ids)} doc_id, оставляем первый")
            # Оставляем первый doc_id, остальные удаляем
            main_doc_id = unique_doc_ids[0]
            for doc_id_to_remove in unique_doc_ids[1:]:
                ids_to_delete.extend(doc_id_groups[doc_id_to_remove])
    
    # Удаляем дубликаты
    if ids_to_delete:
        print(f"\n🗑️  Удаляем {len(ids_to_delete)} чанков-дубликатов...")
        
        # Удаляем батчами по 1000
        deleted_count = 0
        for i in range(0, len(ids_to_delete), 1000):
            batch = ids_to_delete[i:i+1000]
            try:
                collection.delete(ids=batch)
                deleted_count += len(batch)
                if deleted_count % 5000 == 0 or deleted_count == len(ids_to_delete):
                    print(f"  ✅ Удалено {deleted_count} из {len(ids_to_delete)}")
            except Exception as e:
                print(f"  ⚠️  Ошибка: {e}")
        
        print(f"\n✅ Очистка завершена!")
        print(f"📊 Удалено чанков: {deleted_count}")
        print(f"📊 Осталось документов: {collection.count()}")
    else:
        print("\n✅ Дубликатов не найдено!")
    
    return len(ids_to_delete)

if __name__ == "__main__":
    try:
        removed = cleanup_final()
        print(f"\n🎉 Успешно удалено {removed} дубликатов")
    except Exception as e:
        print(f"\n❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()
